"""G3-owned consumer of pinned CMP-02 and actual CMP-06 verifier.
Three local databases form a conservative recovery protocol, not global atomicity.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from .policy import Policy, decide, digest
from .storage import Store, crash

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'vendor/g2'))
from adapters.lab_budget import Budget, NativeLab, BudgetError, canonical

LAB_POLICY = Policy(asset='LAB', unit='minor-scale2', per_request=600, quota=1000)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify(proof):
    p = subprocess.run(['node',str(ROOT/'tools/receipt-bridge.mjs')], input=json.dumps(proof),
                       capture_output=True,text=True,timeout=20,cwd=ROOT)
    if p.returncode:
        raise ValueError('verifier failed closed')
    return json.loads(p.stdout)


def fixture(request_id, amount):
    p = subprocess.run(['node',str(ROOT/'tools/receipt-bridge.mjs')],input=json.dumps(dict(mode='fixture',requestId=request_id,amount=amount)),capture_output=True,text=True,timeout=20,cwd=ROOT)
    if p.returncode: raise ValueError(p.stderr)
    return json.loads(p.stdout)


def backend():
    return NativeLab(ROOT/'.local/native-cli/TraceCli.dll',ROOT/'.local/ledger-prepared')


class Integrated:
    def __init__(self, root):
        self.root=Path(root).resolve(); self.store=Store(self.root/'permission.sqlite3')
        self.budget=Budget(self.root/'budget',backend())

    @classmethod
    def create(cls, root):
        root=Path(root).resolve();root.mkdir(parents=True,exist_ok=False)
        Store(root/'permission.sqlite3').initialize(LAB_POLICY)
        Budget.create(root/'budget',1000,backend())
        obj=cls(root)
        with obj.store.transaction() as db:
            db.execute('CREATE TABLE runs(id TEXT PRIMARY KEY, envelope TEXT NOT NULL, digest TEXT NOT NULL, nonce TEXT UNIQUE NOT NULL)')
            db.execute('CREATE TABLE budget_receipts(id TEXT PRIMARY KEY, raw TEXT NOT NULL, sha256 TEXT NOT NULL)')
            db.execute('CREATE TABLE consumer_refunds(id TEXT PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount>0))')
        return obj

    def run(self, request, proof, *, now=1000, worker='worker-A', fence=1, crash_at=None, reserve_only=False):
        crypt=verify(proof)
        denied=lambda reason:dict(decision=reason,verification=crypt,execution='not-proven',quality='not-proven',downstream_calls=0)
        if not crypt.get('accepted'): return denied('RECEIPT_DENIED')
        expected=proof['expected']
        if expected['requestId']!=request['request_id'] or expected['charge']!={'asset':'LAB','unit':'minor-scale2','amount':str(request['amount'])}:
            return denied('BINDING_DENIED')
        if proof.get('claim')!='output-binding': return denied('CLAIM_DENIED')
        envelope=canonical(dict(request=request,proof=proof)); fingerprint=sha(envelope.encode())
        receipt=crypt['publicCredential']['credentialSubject']['serviceReceipt']
        nonce=canonical([crypt['publicCredential']['issuer'],receipt['domain'],receipt['requestId'],receipt['nonce']])
        with self.store.transaction() as db:
            prior=db.execute('SELECT digest FROM runs WHERE id=?',(request['request_id'],)).fetchone()
            if prior and prior[0]!=fingerprint:return denied('CONFLICT')
            if not prior:
                policy=self.store._policy(db)
                reason=decide(policy,request,now=now,**self.store._totals(db))
                if reason!='ALLOW':return denied(reason)
                if db.execute('SELECT 1 FROM runs WHERE nonce=?',(nonce,)).fetchone():return denied('REPLAY')
                db.execute('INSERT INTO runs VALUES(?,?,?,?)',(request['request_id'],envelope,fingerprint,nonce))
        crash('intent-saved',crash_at)
        admission=self.store.reserve(request,now=now,worker=worker)
        if admission['reason'] not in ('ALLOW','REPLAY'):return denied(admission['reason'])
        if admission.get('state')=='RELEASED':return denied('RELEASED')
        if admission.get('state')=='CONSUMED':
            return dict(decision='REPLAY',verification=crypt,downstream_calls=0,tool=self.store.execute(request,now=now),quality='not-proven')
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM requests WHERE request_id=?',(request['request_id'],)).fetchone()
            policy=self.store._policy(db)
            if row['revision']!=policy.revision:return denied('POLICY_CHANGED')
            if row['worker']!=worker or row['fence']!=fence:return denied('STALE_WORKER')
            totals=self.store._totals(db)
            reason=decide(policy,request,now=now,spent=totals['spent'],reserved=totals['reserved']-request['amount'])
            if reason!='ALLOW':return denied(reason)
        identity=sha(request['request_id'].encode())[:40]
        for op,amount,accepted in [('reserve',request['amount'],'RESERVED'),('commit',0,'COMMITTED')]:
            i=dict(profile='lab-budget-recovery-v1',version='1.0',storeId=self.budget.meta['store_id'],unit='LAB',scale=2,
                   requestId=op+'_'+identity,operation=op,reservationId='r_'+identity,amountMinor=amount,bindingDigest=fingerprint)
            try: result=self.budget.apply(canonical(i).encode())
            except BudgetError as ex:return denied(ex.status)
            if result.get('status')!=accepted:return denied(result.get('status','UNKNOWN'))
            raw=result['receipt']; h=sha(raw.encode())
            if h!=result['receiptSha256']:return denied('RECEIPT_HASH')
            body=json.loads(raw)
            if any(body.get(k)!=i[k] for k in ('profile','version','storeId','requestId','operation','reservationId','bindingDigest','unit','scale')) or body.get('requestDigest')!=sha(canonical(i).encode()):return denied('BUDGET_BINDING')
            with self.store.transaction() as db:
                old=db.execute('SELECT raw,sha256 FROM budget_receipts WHERE id=?',(i['requestId'],)).fetchone()
                if old and tuple(old)!=(raw,h):return denied('RECEIPT_CONFLICT')
                db.execute('INSERT OR IGNORE INTO budget_receipts VALUES(?,?,?)',(i['requestId'],raw,h))
            crash(op+'-recorded',crash_at)
            if op=='reserve' and reserve_only:return dict(decision='RESERVED',verification=crypt,budget=result,downstream_calls=0,quality='not-proven')
        outcome=self.store.execute(request,now=now,worker=worker,fence=fence,crash_at=crash_at)
        return dict(decision=outcome['reason'],verification=crypt,budget=result,tool=outcome,
                    downstream_calls=int(outcome['reason']=='CONSUMED'),execution='synthetic-local-effect' if outcome['reason']=='CONSUMED' else 'no-new-effect',service_execution='issuer-asserted',quality='not-proven')

    def recover(self, request_id, **kwargs):
        with self.store.transaction() as db:
            row=db.execute('SELECT envelope,digest FROM runs WHERE id=?',(request_id,)).fetchone()
        if not row or sha(row[0].encode())!=row[1]:raise ValueError('missing or corrupt saved intent')
        e=json.loads(row[0]);return self.run(e['request'],e['proof'],**kwargs)

    def revoke(self, *, crash_at=None):
        """Trusted operator: stop authority, retain cross-database commitments."""
        return self.store.revoke(crash_at=crash_at, release_held=False)

    def trace(self, request_id):
        local = self.store.trace(request_id)
        identity = sha(request_id.encode())[:40]
        with self.store.transaction() as db:
            receipts = [dict(r) for r in db.execute(
                'SELECT id,raw,sha256 FROM budget_receipts WHERE id IN (?,?,?) ORDER BY id',
                tuple(op+'_'+identity for op in ('reserve','commit','release')))]
        # Missing receipt is never proof of no remote effect or permission to free quota.
        return dict(local=local, budget_receipts=receipts,
                    budget_observation='RECORDED_RECEIPTS_ONLY' if receipts else 'UNKNOWN',
                    recovery='operator-reconcile; no automatic execute or release')

    def refund(self, request_id, refund_id, amount, *, crash_at=None):
        """Trusted operator compensation; native refund first, local capacity last."""
        with self.store.transaction() as db:
            row=db.execute('SELECT digest FROM runs WHERE id=?',(request_id,)).fetchone()
            state=db.execute('SELECT state FROM requests WHERE request_id=?',(request_id,)).fetchone()
        if not row or not state or state[0]!='CONSUMED':raise ValueError('only a locally consumed charge is refundable')
        i=dict(profile='lab-budget-recovery-v1',version='1.0',storeId=self.budget.meta['store_id'],unit='LAB',scale=2,requestId=refund_id,operation='refund',reservationId='r_'+sha(request_id.encode())[:40],amountMinor=amount,bindingDigest=row[0])
        result=self.budget.apply(canonical(i).encode())
        if result['status']!='REFUNDED':return result
        raw=result['receipt'];h=sha(raw.encode());body=json.loads(raw)
        if h!=result['receiptSha256'] or body['requestDigest']!=sha(canonical(i).encode()):raise ValueError('refund receipt mismatch')
        crash('refund-observed',crash_at)
        with self.store.transaction() as db:
            db.execute('INSERT OR IGNORE INTO consumer_refunds VALUES(?,?)',(refund_id,amount))
            old=db.execute('SELECT raw,sha256 FROM budget_receipts WHERE id=?',(refund_id,)).fetchone()
            if old and tuple(old)!=(raw,h):raise ValueError('refund conflict')
            db.execute('INSERT OR IGNORE INTO budget_receipts VALUES(?,?,?)',(refund_id,raw,h))
        return result

    def cancel(self, request_id, *, crash_at=None):
        with self.store.transaction() as db:
            row=db.execute('SELECT digest FROM runs WHERE id=?',(request_id,)).fetchone()
        if not row:raise ValueError('no saved intent')
        identity=sha(request_id.encode())[:40]
        i=dict(profile='lab-budget-recovery-v1',version='1.0',storeId=self.budget.meta['store_id'],unit='LAB',scale=2,requestId='release_'+identity,operation='release',reservationId='r_'+identity,amountMinor=0,bindingDigest=row[0])
        result=self.budget.apply(canonical(i).encode())
        if result['status']=='RELEASED':
            raw=result['receipt'];h=sha(raw.encode())
            body=json.loads(raw)
            if h!=result['receiptSha256'] or body['requestDigest']!=sha(canonical(i).encode()) or any(body.get(k)!=i[k] for k in ('profile','version','storeId','requestId','operation','reservationId','bindingDigest','unit','scale')):raise ValueError('release receipt mismatch')
            crash('release-observed',crash_at)
            with self.store.transaction() as db:
                old=db.execute('SELECT raw,sha256 FROM budget_receipts WHERE id=?',(i['requestId'],)).fetchone()
                if old and tuple(old)!=(raw,h):raise ValueError('release receipt conflict')
                db.execute('INSERT OR IGNORE INTO budget_receipts VALUES(?,?,?)',(i['requestId'],raw,h))
            self.store.release(request_id)
        return result
