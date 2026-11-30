"""Run the real suite and retain machine-readable outcomes and environment."""
import argparse
import json
from pathlib import Path
import platform
import sqlite3
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class Result(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    started = time.perf_counter()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2, resultclass=Result).run(suite)
    report = dict(python=sys.version, os=platform.platform(), sqlite=sqlite3.sqlite_version,
                  storage_profile="sqlite-delete-full-v1", elapsed_seconds=time.perf_counter() - started,
                  tests_run=result.testsRun, passed=result.passed,
                  failures=[dict(test=str(t), trace=trace) for t, trace in result.failures],
                  errors=[dict(test=str(t), trace=trace) for t, trace in result.errors],
                  successful=result.wasSuccessful(),
                  coverage={
                      "core": "Synthetic SYN/credit decisions and same-SQLite effect/concurrency/crash profile.",
                      "consumer_acceptance": {
                          "CMP-02": "lab-budget-recovery-v1/1.0, LAB/scale2; pinned G2 Budget/NativeLab",
                          "CMP-06": "vc-jws-eddsa-receipt/0.1.0; service-receipt/0.1.0; pinned G6 verifier and jose6.2.18",
                          "interpretation": "Scoped acceptance tests; see actual passed/failures/errors, not a blanket compatibility certification."
                      }
                  },
                  limits=["Abrupt process-exit crash injection, not physical power loss or filesystem fault injection.",
                          "Integrated acceptance is limited to the pinned producer versions and synthetic LAB profile.",
                          "Three independent databases; no global transaction or external-wallet atomicity.",
                          "No general upstream-version compatibility or production security certification."])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
