"""Bounded LAB/scale2 policy coordinator over SQLite + unchanged native ledger.

No journal engine lives here. Two stores, conservative pending allocations and
idempotent native identities form a recoverable protocol, not a global transaction.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import time
import uuid

PROFILE = 'lab-budget-recovery-v1'
VERSION = '1.0'
APP_ID = 0x47324231
LIMIT = 10**12
MAX_REQUESTS, MAX_RESERVATIONS, MAX_EFFECTS = 2048, 256, 1000
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z', re.ASCII)
DIGEST = re.compile(r'[a-f0-9]{64}\Z', re.ASCII)

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)

def digest(value):
    return hashlib.sha256(value.encode('utf8')).hexdigest()

class BudgetError(Exception):
    def __init__(self, code, status='UNKNOWN'):
        super().__init__(code)
        self.code, self.status = code, status

def parse_intent(raw):
    if len(raw) > 16384:
        raise BudgetError('INPUT_LIMIT', 'INVALID')
    def pairs(items):
        if len({k for k, _ in items}) != len(items):
            raise BudgetError('DUPLICATE_PROPERTY', 'INVALID')
        return dict(items)
    def integer(token):
        if len(token)>13 or not re.fullmatch(r'0|[1-9][0-9]*',token):
            raise BudgetError('INTEGER_ENCODING','INVALID')
        return int(token)
    try:
        i = json.loads(raw, object_pairs_hook=pairs, parse_int=integer, parse_constant=lambda _: None)
        fields = {'profile','version','storeId','requestId','operation','reservationId','amountMinor','unit','scale','bindingDigest'}
        if not isinstance(i, dict) or set(i) != fields:
            raise BudgetError('INTENT_SHAPE', 'INVALID')
        if i['profile'] != PROFILE or i['version'] != VERSION or i['unit'] != 'LAB' or type(i['scale']) is not int or i['scale'] != 2:
            raise BudgetError('PROFILE_UNIT', 'INVALID')
        if not isinstance(i['storeId'], str) or not re.fullmatch('[a-f0-9]{32}', i['storeId']):
            raise BudgetError('STORE_ID', 'INVALID')
        if any(not isinstance(i[k], str) or not IDENTIFIER.fullmatch(i[k]) for k in ('requestId','reservationId')):
            raise BudgetError('IDENTITY', 'INVALID')
        if not isinstance(i['bindingDigest'], str) or not DIGEST.fullmatch(i['bindingDigest']):
            raise BudgetError('BINDING_DIGEST', 'INVALID')
        if i['operation'] not in ('reserve','release','commit','refund'):
            raise BudgetError('OPERATION', 'INVALID')
        amount = i['amountMinor']
        if type(amount) is not int or not 0 <= amount <= LIMIT:
            raise BudgetError('AMOUNT', 'INVALID')
        if (i['operation'] in ('reserve','refund')) != (amount > 0):
            raise BudgetError('OPERATION_AMOUNT', 'INVALID')
        return i
    except (ValueError, TypeError, RecursionError):
        raise BudgetError('JSON_INVALID', 'INVALID') from None

class NativeLab:
    """Reuses the existing hash-pinned C# adapter and its native receipt checks."""
    def __init__(self, cli, prepared):
        self.cli, self.prepared = str(Path(cli).resolve()), str(Path(prepared).resolve())

    def _call(self, args, cwd):
        try:
            p = subprocess.run(['dotnet', self.cli, *map(str, args)], cwd=cwd,
                               capture_output=True, text=True, timeout=25)
            if p.returncode != 0:
                raise BudgetError('NATIVE_INCOMPLETE')
            return json.loads(p.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            raise BudgetError('NATIVE_RESPONSE_UNKNOWN') from None

    def init(self, root):
        result = self._call(['lab-init', self.prepared, root / 'journal'], root)
        if result.get('unit') != 'LAB' or result.get('scale') != 2:
            raise BudgetError('NATIVE_INIT_UNKNOWN')
        return result['bookId']

    def post(self, root, book_id, effect):
        inputs = root / 'inputs'
        inputs.mkdir(exist_ok=True)
        i = dict(profile='lab-service-credit-journal-v1', version='1.0', bookId=book_id,
                 effectId=effect['native_id'], operation='charge' if effect['kind']=='commit' else 'refund',
                 unit='LAB', scale=2, amountMinor=effect['amount'])
        path = inputs / (uuid.uuid4().hex + '.json')
        with path.open('x', encoding='utf8', newline='\n') as f:
            f.write(canonical(i))
        return self._call(['lab-post', self.prepared, root/'journal', path, inputs], root)

SCHEMA = """
CREATE TABLE metadata(id INTEGER PRIMARY KEY CHECK(id=1),profile TEXT NOT NULL,version TEXT NOT NULL,store_id TEXT NOT NULL,book_id TEXT NOT NULL,cap INTEGER NOT NULL CHECK(cap BETWEEN 1 AND 1000000000000)) STRICT;
CREATE TABLE reservations(id TEXT PRIMARY KEY,amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 1000000000000),binding TEXT NOT NULL,state TEXT NOT NULL CHECK(state IN ('RESERVED','RELEASED','COMMIT_PENDING','COMMITTED')),commit_effect TEXT) STRICT;
CREATE TABLE requests(id TEXT PRIMARY KEY,canonical TEXT NOT NULL,digest TEXT NOT NULL,operation TEXT NOT NULL,reservation_id TEXT NOT NULL,binding TEXT NOT NULL,receipt TEXT,receipt_hash TEXT) STRICT;
CREATE TABLE effects(id TEXT PRIMARY KEY REFERENCES requests(id),kind TEXT NOT NULL CHECK(kind IN ('commit','refund')),reservation_id TEXT NOT NULL REFERENCES reservations(id),amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 1000000000000),native_id TEXT NOT NULL UNIQUE,native_json TEXT NOT NULL,phase TEXT NOT NULL CHECK(phase IN ('PENDING','DONE')),fence INTEGER NOT NULL DEFAULT 0,lease_until INTEGER NOT NULL DEFAULT 0,native_receipt TEXT,native_hash TEXT) STRICT;
CREATE TRIGGER request_identity_immutable BEFORE UPDATE OF id,canonical,digest,operation,reservation_id,binding ON requests BEGIN SELECT RAISE(ABORT,'request identity immutable'); END;
CREATE TRIGGER request_receipt_immutable BEFORE UPDATE OF receipt,receipt_hash ON requests WHEN OLD.receipt IS NOT NULL BEGIN SELECT RAISE(ABORT,'receipt immutable'); END;
CREATE TRIGGER reservation_identity_immutable BEFORE UPDATE OF id,amount,binding ON reservations BEGIN SELECT RAISE(ABORT,'reservation identity immutable'); END;
CREATE TRIGGER effect_plan_immutable BEFORE UPDATE OF id,kind,reservation_id,amount,native_id,native_json ON effects BEGIN SELECT RAISE(ABORT,'effect plan immutable'); END;
CREATE TRIGGER metadata_immutable BEFORE UPDATE ON metadata BEGIN SELECT RAISE(ABORT,'metadata immutable'); END;
"""

@dataclass(frozen=True)
class Ticket:
    request_id: str
    fence: int

class Budget:
    def __init__(self, root, backend, *, _clock=None, _probe=None, lease_ms=60000):
        self.root, self.backend = Path(root).resolve(), backend
        self.clock = _clock or (lambda: time.time_ns()//1000000)
        self.probe = _probe or (lambda stage: None)
        if type(lease_ms) is not int or not 100 <= lease_ms <= 120000:
            raise BudgetError('LEASE_CONFIG', 'INVALID')
        self.lease_ms = lease_ms
        self.db = self.root/'budget.sqlite'
        if not self.db.is_file():
            raise BudgetError('STORE_MISSING')
        with self._connection() as c:
            if c.execute('PRAGMA application_id').fetchone()[0] != APP_ID or c.execute('PRAGMA user_version').fetchone()[0] != 1:
                raise BudgetError('STORE_PROFILE', 'HOLD')
            self.meta = dict(c.execute('SELECT * FROM metadata WHERE id=1').fetchone())
            if self.meta['profile'] != PROFILE or self.meta['version'] != VERSION:
                raise BudgetError('STORE_PROFILE', 'HOLD')

    @classmethod
    def create(cls, root, cap, backend):
        root = Path(root).resolve()
        if type(cap) is not int or not 1 <= cap <= LIMIT:
            raise BudgetError('CAP', 'INVALID')
        root.mkdir()  # Never initialize over an existing book/store.
        (root/'INIT-PENDING').write_text(PROFILE, encoding='ascii')
        book = backend.init(root)
        store = uuid.uuid4().hex
        c = sqlite3.connect(root/'budget.sqlite', isolation_level=None)
        try:
            c.execute('PRAGMA journal_mode=DELETE')
            c.execute('PRAGMA synchronous=FULL')
            c.execute('PRAGMA foreign_keys=ON')
            c.executescript('BEGIN IMMEDIATE;'+SCHEMA)
            c.execute('INSERT INTO metadata VALUES(1,?,?,?,?,?)', (PROFILE,VERSION,store,book,cap))
            c.execute(f'PRAGMA application_id={APP_ID}')
            c.execute('PRAGMA user_version=1')
            c.commit()
        finally:
            c.close()
        (root/'READY').write_text(store, encoding='ascii')
        return cls(root, backend)

    @contextmanager
    def _connection(self):
        c = None
        try:
            c = sqlite3.connect(self.db.as_uri()+'?mode=rw', uri=True, isolation_level=None, timeout=1)
            c.row_factory = sqlite3.Row
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('PRAGMA synchronous=FULL')
            if c.execute('PRAGMA journal_mode').fetchone()[0].lower() != 'delete':
                raise BudgetError('STORE_JOURNAL_MODE', 'HOLD')
            yield c
        except sqlite3.Error:
            raise BudgetError('STORAGE_UNKNOWN') from None
        finally:
            if c is not None:
                if c.in_transaction:
                    c.rollback()
                c.close()

    @contextmanager
    def _transaction(self, stage):
        with self._connection() as c:
            c.execute('BEGIN IMMEDIATE')
            yield c
            self.probe(stage+'_before_commit')
            c.commit()
            self.probe(stage+'_after_commit')

    def _quota(self, c):
        held = c.execute("SELECT COALESCE(SUM(amount),0) FROM reservations WHERE state IN ('RESERVED','COMMIT_PENDING')").fetchone()[0]
        gross = c.execute("SELECT COALESCE(SUM(amount),0) FROM reservations WHERE state='COMMITTED'").fetchone()[0]
        returned = c.execute("SELECT COALESCE(SUM(amount),0) FROM effects WHERE kind='refund' AND phase='DONE'").fetchone()[0]
        pending = c.execute("SELECT COALESCE(SUM(amount),0) FROM effects WHERE kind='refund' AND phase='PENDING'").fetchone()[0]
        used = held+gross-returned
        if returned > gross or not 0 <= used <= self.meta['cap']:
            raise BudgetError('QUOTA_INVARIANT', 'HOLD')
        return dict(capMinor=self.meta['cap'],heldMinor=held,committedNetMinor=gross-returned,
                    pendingRefundMinor=pending,usedMinor=used,availableMinor=self.meta['cap']-used)

    def _receipt(self, c, i, status, code, native=None):
        reservation=c.execute('SELECT * FROM reservations WHERE id=?',(i['reservationId'],)).fetchone()
        effect=c.execute('SELECT * FROM effects WHERE id=?',(i['requestId'],)).fetchone()
        receipt = dict(schema='cmp02-budget-receipt-v1',profile=PROFILE,version=VERSION,
            storeId=self.meta['store_id'],requestId=i['requestId'],requestDigest=digest(canonical(i)),
            reservationId=i['reservationId'],bindingDigest=i['bindingDigest'],operation=i['operation'],
            unit='LAB',scale=2,status=status,code=code,requestAmountMinor=i['amountMinor'],
            effectAmountMinor=0 if status=='REJECTED' else (i['amountMinor'] if i['operation'] in ('reserve','refund') else reservation['amount']),
            chargeRequestId=None if reservation is None else reservation['commit_effect'],
            nativeRequestId=None if effect is None else effect['native_id'],quotaAtDecision=self._quota(c),
            nativeReceipt=None if native is None else native['receipt'],
            nativeReceiptSha256=None if native is None else native['hash'],
            nativeSequence=None if native is None else native['sequence'])
        text = canonical(receipt)
        c.execute('UPDATE requests SET receipt=?,receipt_hash=? WHERE id=?', (text,digest(text),i['requestId']))
        return self._saved(c.execute('SELECT * FROM requests WHERE id=?',(i['requestId'],)).fetchone())

    @staticmethod
    def _saved(row):
        if row['receipt'] is None:
            return dict(status='UNKNOWN',code='EFFECT_PENDING',requestId=row['id'],requestDigest=row['digest'])
        if digest(row['receipt']) != row['receipt_hash']:
            raise BudgetError('RECEIPT_CHANGED', 'HOLD')
        return dict(status=json.loads(row['receipt'])['status'],receipt=row['receipt'],receiptSha256=row['receipt_hash'])

    def _verify_native(self, effect, receipt, receipt_hash):
        try:
            r = json.loads(receipt)
            expected = dict(schema='synthetic-post-receipt-v1',profile='synthetic-ledger-v1',
                bookId=self.meta['book_id'],requestId=effect['native_id'],unit='LAB',scale=2,
                totalDebitMinor=effect['amount'],requestSha256=digest(effect['native_json']))
            if digest(receipt) != receipt_hash or any(r.get(k) != v for k,v in expected.items()) or type(r.get('sequence')) is not int or not 1 <= r['sequence'] <= 1000:
                raise ValueError()
            return dict(receipt=receipt,hash=receipt_hash,sequence=r['sequence'])
        except (ValueError, TypeError):
            raise BudgetError('NATIVE_BINDING_UNKNOWN') from None

    def _audit_native(self, c):
        """Read-only consistency barrier, not an authenticated history/backup."""
        plans = {r['native_id']:dict(r) for r in c.execute('SELECT * FROM effects')}
        seen = set()
        try:
            with sqlite3.connect((self.root/'journal/book.sqlite').as_uri()+'?mode=ro',uri=True,timeout=1) as n:
                if n.execute('SELECT book_id FROM meta WHERE id=1').fetchone()[0] != self.meta['book_id']:
                    raise BudgetError('JOURNAL_BOOK_CHANGED', 'HOLD')
                for row in n.execute('SELECT request_id,canonical,request_hash,receipt,receipt_hash FROM journal'):
                    native_id, payload, payload_hash, receipt, receipt_hash = row
                    effect = plans.get(native_id)
                    if effect is None or payload != effect['native_json'] or payload_hash != digest(payload):
                        raise BudgetError('JOURNAL_UNPLANNED_OR_CONFLICTING', 'HOLD')
                    verified = self._verify_native(effect,receipt,receipt_hash)
                    if effect['phase']=='DONE' and (effect['native_receipt']!=receipt or effect['native_hash']!=verified['hash']):
                        raise BudgetError('CONFIRMED_RECEIPT_CHANGED', 'HOLD')
                    seen.add(native_id)
        except sqlite3.Error:
            raise BudgetError('JOURNAL_STORAGE_UNKNOWN') from None
        if any(p['phase']=='DONE' and p['native_id'] not in seen for p in plans.values()):
            raise BudgetError('CONFIRMED_EFFECT_MISSING', 'HOLD')
        return dict(nativeEffects=len(seen),pendingPlans=sum(p['phase']=='PENDING' for p in plans.values()),
                    uncertainNativeEffects=sum(p['phase']=='PENDING' and k in seen for k,p in plans.items()))

    def status(self):
        with self._transaction('status') as c:
            return dict(profile=PROFILE,version=VERSION,storeId=self.meta['store_id'],unit='LAB',scale=2,
                        quota=self._quota(c),reconciliation=self._audit_native(c))

    def inspect(self,request_id):
        with self._transaction('inspect') as c:
            self._audit_native(c)
            row=c.execute('SELECT * FROM requests WHERE id=?',(request_id,)).fetchone()
            if row is None:raise BudgetError('REQUEST_MISSING','INVALID')
            result=self._saved(row)
            if row['receipt'] is None:
                e=c.execute('SELECT phase,fence,lease_until,native_id FROM effects WHERE id=?',(request_id,)).fetchone()
                result.update(effectState=e['phase'],fence=e['fence'],leaseUntilMs=e['lease_until'],nativeRequestId=e['native_id'])
            return result

    def apply(self, raw, *, drive=True):
        i = parse_intent(raw)
        if i['storeId'] != self.meta['store_id']:
            raise BudgetError('STORE_SCOPE', 'INVALID')
        result = None
        with self._transaction('admission') as c:
            self._audit_native(c)
            previous = c.execute('SELECT * FROM requests WHERE id=?',(i['requestId'],)).fetchone()
            if previous:
                if previous['canonical'] != canonical(i):
                    raise BudgetError('IDENTITY_CONFLICT', 'CONFLICT')
                result = self._saved(previous)
            else:
                if c.execute('SELECT COUNT(*) FROM requests').fetchone()[0] >= MAX_REQUESTS:
                    raise BudgetError('REQUEST_CAPACITY')
                c.execute('INSERT INTO requests(id,canonical,digest,operation,reservation_id,binding) VALUES(?,?,?,?,?,?)',
                          (i['requestId'],canonical(i),digest(canonical(i)),i['operation'],i['reservationId'],i['bindingDigest']))
                r = c.execute('SELECT * FROM reservations WHERE id=?',(i['reservationId'],)).fetchone()
                op = i['operation']
                denial = None
                if op=='reserve':
                    if r: denial='RESERVATION_EXISTS'
                    elif c.execute('SELECT COUNT(*) FROM reservations').fetchone()[0] >= MAX_RESERVATIONS: denial='RESERVATION_CAPACITY'
                    elif i['amountMinor'] > self._quota(c)['availableMinor']: denial='BUDGET_EXCEEDED'
                    else:
                        c.execute("INSERT INTO reservations VALUES(?,?,?,'RESERVED',NULL)",(i['reservationId'],i['amountMinor'],i['bindingDigest']))
                        result=self._receipt(c,i,'RESERVED','OK')
                elif r is None: denial='RESERVATION_MISSING'
                elif r['binding'] != i['bindingDigest']: denial='RESERVATION_BINDING'
                elif op=='release':
                    if r['state']!='RESERVED': denial='RELEASE_NOT_ELIGIBLE'
                    else:
                        c.execute("UPDATE reservations SET state='RELEASED' WHERE id=?",(r['id'],))
                        result=self._receipt(c,i,'RELEASED','OK')
                elif op=='commit' and r['state']!='RESERVED': denial='COMMIT_NOT_ELIGIBLE'
                elif op=='refund' and r['state']!='COMMITTED': denial='REFUND_NOT_ELIGIBLE'
                elif op=='refund' and i['amountMinor']+c.execute("SELECT COALESCE(SUM(amount),0) FROM effects WHERE kind='refund' AND reservation_id=?",(r['id'],)).fetchone()[0] > r['amount']:
                    denial='REFUND_EXCEEDS_CHARGE'
                if result is None and denial is None:
                    if c.execute('SELECT COUNT(*) FROM effects').fetchone()[0] >= MAX_EFFECTS:
                        denial='EFFECT_CAPACITY'
                    else:
                        amount=r['amount'] if op=='commit' else i['amountMinor']
                        native_id=digest(canonical(dict(profile=PROFILE,storeId=self.meta['store_id'],effectId=i['requestId'])))
                        charge=op=='commit'
                        native=dict(profile='synthetic-ledger-v1',bookId=self.meta['book_id'],requestId=native_id,unit='LAB',scale=2,
                            splits=[dict(account='cash',debit=amount if charge else 0,credit=0 if charge else amount),
                                    dict(account='clearing',debit=0 if charge else amount,credit=amount if charge else 0)])
                        # Fixed field order matches the unchanged native canonical request.
                        native_text=json.dumps(native,separators=(',',':'))
                        c.execute("INSERT INTO effects(id,kind,reservation_id,amount,native_id,native_json,phase) VALUES(?,?,?,?,?,?,'PENDING')",
                                  (i['requestId'],op,r['id'],amount,native_id,native_text))
                        if op=='commit':
                            c.execute("UPDATE reservations SET state='COMMIT_PENDING',commit_effect=? WHERE id=?",(i['requestId'],r['id']))
                        result=dict(status='UNKNOWN',code='EFFECT_PENDING',requestId=i['requestId'],requestDigest=digest(canonical(i)))
                if denial:
                    result=self._receipt(c,i,'REJECTED',denial)
                self._quota(c)
        if result['status']=='UNKNOWN' and drive:
            return self.recover(i['requestId'])
        return result

    def _claim(self, request_id):
        with self._transaction('claim') as c:
            self._audit_native(c)
            row=c.execute('SELECT * FROM requests WHERE id=?',(request_id,)).fetchone()
            if row is None: raise BudgetError('REQUEST_MISSING','INVALID')
            if row['receipt'] is not None: return self._saved(row)
            e=c.execute('SELECT * FROM effects WHERE id=?',(request_id,)).fetchone()
            if e is None: raise BudgetError('PLAN_MISSING','HOLD')
            now=self.clock()
            if e['lease_until']>now: raise BudgetError('WORKER_IN_PROGRESS')
            token=e['fence']+1
            c.execute('UPDATE effects SET fence=?,lease_until=? WHERE id=?',(token,now+self.lease_ms,request_id))
            return Ticket(request_id,token)

    def _current(self,c,ticket):
        e=c.execute('SELECT * FROM effects WHERE id=?',(ticket.request_id,)).fetchone()
        if e is None or e['fence']!=ticket.fence or e['lease_until']<=self.clock():
            raise BudgetError('STALE_WORKER')
        return dict(e)

    def _dispatch(self,ticket):
        with self._connection() as c:
            effect=self._current(c,ticket)
        self.probe('before_native')
        result=self.backend.post(self.root,self.meta['book_id'],effect)
        try:
            verified=self._verify_native(effect,result['nativeReceipt'],result['nativeReceiptSha256'])
        except (KeyError,TypeError):
            raise BudgetError('NATIVE_RESPONSE_UNKNOWN') from None
        self.probe('after_native')
        return verified

    def _finalize(self,ticket,native):
        with self._transaction('finalize') as c:
            self._audit_native(c)
            effect=self._current(c,ticket)
            request=c.execute('SELECT * FROM requests WHERE id=?',(ticket.request_id,)).fetchone()
            if effect['phase']=='DONE': return self._saved(request)
            verified=self._verify_native(effect,native['receipt'],native['hash'])
            # A well-shaped/hash-consistent response is insufficient: require the
            # actual committed native row before releasing any policy credit.
            try:
                n=sqlite3.connect((self.root/'journal/book.sqlite').as_uri()+'?mode=ro',uri=True,timeout=1)
                try:
                    row=n.execute('SELECT seq,canonical,receipt,receipt_hash FROM journal WHERE request_id=?',(effect['native_id'],)).fetchone()
                finally:n.close()
            except sqlite3.Error:
                raise BudgetError('JOURNAL_STORAGE_UNKNOWN') from None
            if row is None or tuple(row)!=(verified['sequence'],effect['native_json'],verified['receipt'],verified['hash']):
                raise BudgetError('NATIVE_EFFECT_NOT_OBSERVED')
            if effect['kind']=='commit':
                r=c.execute('SELECT * FROM reservations WHERE id=?',(effect['reservation_id'],)).fetchone()
                if r['state']!='COMMIT_PENDING' or r['commit_effect']!=effect['id']:
                    raise BudgetError('COMMIT_STATE_CHANGED','HOLD')
                c.execute("UPDATE reservations SET state='COMMITTED' WHERE id=?",(r['id'],))
            c.execute("UPDATE effects SET phase='DONE',native_receipt=?,native_hash=? WHERE id=?",
                      (verified['receipt'],verified['hash'],effect['id']))
            intent=json.loads(request['canonical'])
            return self._receipt(c,intent,'COMMITTED' if effect['kind']=='commit' else 'REFUNDED','OK',verified)

    def recover(self, request_id):
        ticket=self._claim(request_id)
        if isinstance(ticket,dict): return ticket
        try:
            return self._finalize(ticket,self._dispatch(ticket))
        except BudgetError as e:
            if e.status=='HOLD': raise
            return dict(status='UNKNOWN',code=e.code,requestId=request_id)
