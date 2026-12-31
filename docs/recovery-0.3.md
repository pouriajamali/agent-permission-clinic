# Revocation across process death — 0.3.0

Maintained by [Pouria Jamali](https://github.com/pouriajamali). MIT.

An operator reserves quota, then revokes the permission while the worker is stopped. Restarting the same request must not create a synthetic tool effect. This release adds a bounded executable demonstration and durable reservation transition traces.

## Quickstart

Use Python 3.11+ with standard-library SQLite from an extracted source root:

```sh
python -m clinic --recovery-demo local-results/recovery --output local-results/recovery.json
python -m unittest discover -s tests -p test_recovery.py -v
```

The JSON profile is `revoke-restart-v1`. Expect `mismatches: 0` and three cases. For `revoke-before-commit` and `revoke-after-commit`, expect decision `RELEASED`, zero tool calls, zero spent/reserved, fence 2 and two `NO_CHANGE` release retries. The operator retries the interrupted revoke before execution. The positive case without revocation consumes once; its retry returns `REPLAY` with exactly one synthetic effect. Workers really exit with code 91; this is not an exception-only simulation. The command exits 0 for matching expectations, 1 for mismatches, 2 for invalid input or worker failure. Run output directories are local and excluded from source distribution.

```mermaid
flowchart LR
  R[Reserve quota] --> S[Worker exits 91]
  S --> V[Operator commits revoke]
  V --> F[Revision and fence advance]
  F --> X[Restart: no tool effect]
  X --> T[Read durable reservation trace]
  T --> C{Storage profile}
  C --> L[Core: released once]
  C --> H[Integrated: hold until receipt-backed reconciliation]
```

## Enforcement and uncertain budget state

`Store.execute` checks request digest, reservation state, worker/fence, policy revision, authority and quota in the same transaction that creates the unique synthetic effect. Revocation rotates held-request fences and advances the policy revision once. Repeated revocation is idempotent. A revoke rolled back before commit was never durable; it must be retried. A tool effect committed before revocation remains consumed and is not undone.

Core `Store.revoke()` releases only same-database synthetic holds. `Integrated.revoke()` retains holds, including where a budget reserve or commit receipt was recorded before the worker stopped. Calling `Store.revoke()` on an integrated store also retains these holds. Recovery never turns receipt verification or an existing reservation into fresh authority. Policy denial returns zero downstream tool calls. G2 journal entries are budget evidence, not G3 tool execution.

Use `Integrated.trace(request_id)` to inspect the local reservation, durable transition events and the original saved budget receipt strings and SHA256 values. This read does not call the budget backend. Missing receipts are `UNKNOWN`, not proof of no effect. Saved receipts are historical observations, not a fresh certification of current upstream state. Unknown/HOLD results retain local capacity. Operator `cancel` releases local capacity only after a binding-checked G2 RELEASED receipt. A crash after that upstream release but before local recording conservatively over-reserves locally; retry uses the same release identity and records/releases once. A committed budget charge cannot be cancelled into free quota. Do not refund it automatically or rerun the tool; operator reconciliation remains required.

## Upgrade and compatibility

Back up closed local databases before upgrading; keep the previous source for rollback. No bulk rewrite or unit conversion is performed. Storage remains `sqlite-delete-full-v1`, user_version 1. The additive `reservation_trace` table is created on a transition in its transaction. Existing reservations remain readable; older transitions have no fabricated history. New traces contain synthetic request data and belong in private local evidence, not public bug reports with real data. An older binary cannot produce the new trace history or the integrated hold guarantee: do not roll back an active recovery session to it.

SYN/credit core and LAB/minor-scale2 integration are unchanged. CMP-02 `lab-budget-recovery-v1/1.0` and CMP-06 `vc-jws-eddsa-receipt/0.1.0`, receipt `service-receipt/0.1.0`, retain their pins. [Full-suite prerequisites](../README.md#full-suite-core-plus-pinned-consumer-acceptance) and [0.2 integration guide](delivery-0.2.md) still apply. Full discovery includes the new integrated recovery tests; the source ZIP contains no installed native runtime or jose package.

## Validation boundaries

Tests stop after budget reserve and after budget commit, interrupt revocation on both sides of commit, and interrupt cancellation between upstream release and local recording. They check restart denial, retained/released quota, receipt identity, zero duplicate local effects, repeated cancellation, UNKNOWN/HOLD, fencing, and the existing positive non-revoked consumer flow. The core demo contains independent literal expected outcomes. Existing process-race, identity, policy and verifier acceptance tests remain regressions.

Three independent databases have no global atomicity. This is synthetic local execution, not a wallet, external transaction, production certification, power-loss test or proof of a remote service's execution. Trusted operator control of policy, clock and storage remains required. No new hosted workflow runs are needed or authorized.
