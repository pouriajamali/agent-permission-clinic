import tempfile
import unittest
from pathlib import Path
from clinic.recovery import recovery_demo, REQUEST
from clinic.storage import Store


class RecoveryTests(unittest.TestCase):
    def test_real_stop_revoke_restart_and_positive(self):
        root=Path(__file__).resolve().parents[1]/'.test-tmp';root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            report=recovery_demo(tmp)
            self.assertEqual(0,report['mismatches'])
            self.assertEqual(3,len(report['cases']))

    def test_legacy_v1_additive_trace_and_unknown_hold(self):
        root=Path(__file__).resolve().parents[1]/'.test-tmp';root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            store=Store(Path(tmp)/'case.sqlite3');store.initialize()
            store.reserve(REQUEST,now=1000)
            with store.transaction() as db:db.execute('DROP TABLE reservation_trace')
            self.assertEqual([],store.trace(REQUEST['request_id'])['events'])
            store.take_over(REQUEST['request_id'],worker='new')
            store.revoke(release_held=False)
            first=store.trace(REQUEST['request_id'])
            store.revoke(release_held=False)
            self.assertEqual(first,Store(store.path).trace(REQUEST['request_id']))
            self.assertEqual('STALE_WORKER',store.execute(REQUEST,now=1000)['reason'])
            self.assertEqual('POLICY_CHANGED',store.execute(REQUEST,now=1000,worker='new',fence=3)['reason'])
            self.assertEqual(6,first['reserved'])
            self.assertEqual(['FENCE_ROTATED','REVOKED_HOLD'],[e['event'] for e in first['events']])
            self.assertEqual([],store.snapshot()['effects'])
