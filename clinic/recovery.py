"""Bounded, local process-death demonstration with independent expectations."""
import multiprocessing
from pathlib import Path
import tempfile
from .storage import Store

REQUEST = dict(request_id='recovery-A', permission_id='permit-1', actor='agent-A',
               tool='synthetic-transfer', asset='SYN', unit='credit',
               destination='merchant-A', amount=6)


def stopped_worker(path, operation, point):
    store = Store(path)
    if operation == 'reserve':
        store.reserve(REQUEST, now=1000, crash_at=point)
    else:
        store.revoke(crash_at=point)


def stop(path, operation, point):
    p = multiprocessing.get_context('spawn').Process(target=stopped_worker, args=(str(path),operation,point))
    p.start()
    p.join(20)
    if p.is_alive():
        p.terminate(); p.join(5)
        raise ValueError('worker exceeded bounded deadline')
    if p.exitcode != 91:
        raise ValueError('worker did not reach requested abrupt exit')
    return p.exitcode


def recovery_demo(directory):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    cases = []
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        for point in ('revoke-before-commit','revoke-after-commit'):
            path = Path(tmp)/(point+'.sqlite3'); store = Store(path); store.initialize()
            stop(path, 'reserve', 'reserve-after-commit')
            stop(path, 'revoke', point)
            recovered = Store(path)
            # A lost pre-commit revoke must be durably retried by the operator.
            recovered.revoke()
            before = recovered.trace(REQUEST['request_id'])
            result = recovered.execute(REQUEST, now=1000)
            releases = [recovered.release(REQUEST['request_id'])['reason'] for _ in range(2)]
            after = recovered.snapshot()
            expected = dict(decision='RELEASED', tool_calls=0, reserved=0, spent=0,
                            release_retries=['NO_CHANGE','NO_CHANGE'], fence=2)
            actual = dict(decision=result['reason'], tool_calls=len(after['effects']),
                          reserved=after['reserved'], spent=after['spent'],
                          release_retries=releases, fence=before['request']['fence'])
            cases.append(dict(case=point, worker_exit=91, expected=expected, actual=actual,
                              match=expected==actual, trace=before))
        path = Path(tmp)/'positive.sqlite3'; store=Store(path); store.initialize()
        stop(path,'reserve','reserve-after-commit')
        first=Store(path).execute(REQUEST,now=1000)
        retry=Store(path).execute(REQUEST,now=1000)
        actual=dict(first=first['reason'],retry=retry['reason'],tool_calls=len(store.snapshot()['effects']))
        expected=dict(first='CONSUMED',retry='REPLAY',tool_calls=1)
        cases.append(dict(case='positive-without-revoke',expected=expected,actual=actual,match=expected==actual))
    return dict(profile='revoke-restart-v1', mode='synthetic-local-process-recovery', cases=cases,
                mismatches=sum(not c['match'] for c in cases),
                limits=['Abrupt process death, not power loss.', 'Same SQLite synthetic effect only.',
                        'Revocation must commit or be retried before execution; no external transaction.'])
