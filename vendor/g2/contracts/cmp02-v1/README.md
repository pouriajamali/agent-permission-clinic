# CMP-02 LAB budget/recovery consumer contract1.0

Profile `lab-budget-recovery-v1`, version `1.0`, unit **LAB scale2 only**. This is a new bounded policy/coordinator contract; `lab-service-credit-journal-v1` remains journal-only. LI.FI/token/chain/u256 traces are independent. The optional native dependency remains the existing pinned Ledger binary and existing C# wrapper. No shared source/pin/helper changed, no replacement ledger or CI was introduced.

## API and wire identity

Python module: `adapters.lab_budget.Budget`, `NativeLab`. JSON CLI: `tools/lab_budget_cli.py --journal-cli <TraceCli.dll> --prepared <verified-ledger-root> <command>`. Commands: `create <fresh-root> <capMinor>`, `apply <root> <intent.json>`, `inspect <root> <requestId>`, `recover <root> <requestId>`, `status <root>`. Create refuses an existing directory. No production fault-injection command exists.

See [intent schema](intent.schema.json). All fields are required; extra/duplicate keys, wrong unit/scale/store/binding and unsupported operation are rejected. IDs are case-sensitive ASCII1..64 chars. Numbers are unsigned integer **digit tokens** only; JSON Schema's mathematical integer type alone cannot express the wire rejection of1.0,1e0 or-0. Native requests and external binding fingerprints are separate identities. Canonical request: compact UTF-8 JSON, ASCII key sort, integer tokens, no spaces/BOM/newline. Request digest is SHA256 of those bytes. Same store/requestId with a different canonical payload returns CONFLICT without changing policy. Same payload resolves the saved historical decision, including denials, rather than recomputing it against today's capacity.

## Operations and effects

| Operation | amountMinor | Preconditions | Durable result |
|---|---|---|---|
| reserve | positive1..10^12 | fresh reservationId, same store, enough uncommitted capacity | RESERVED; no native journal effect |
| release | 0 | reservation is still RESERVED, matching binding | RELEASED; frees held capacity; no journal effect |
| commit | 0 | matching RESERVED reservation | COMMIT_PENDING plan holds capacity; verified native charge then COMMITTED |
| refund | positive | matching COMMITTED charge, finalized+pending refunds+new amount <= original charge | PENDING holds refund entitlement; verified native reverse effect then REFUNDED and frees capacity |

Cap is immutable1..10^12. Atomic admission uses one real control SQLite transaction: `held(reserved+commit-pending)+committed charges-finalized refunds <=cap`. Pending refunds do not free cap. Pending refunds do consume refund entitlement. Refunds reference the actual reservation's committed charge; the bindingDigest must match that reservation. No available balance from tokens or arbitrary ledger balances is inferred. Limits:2048 requests,256 reservations,1000 native effect plans per store; reaching a guard is an explicit rejection/unknown, never unbounded growth.

## Receipts, errors and status

Terminal response: `{status, receipt, receiptSha256}`. `receipt` is the exact saved compact JSON string; consumers hash UTF-8 bytes **without reserializing it**. Contents: schema=`cmp02-budget-receipt-v1`, profile/version/storeId/requestId/requestDigest, operation/reservationId/bindingDigest, unit/scale, status/code, requestAmountMinor, effectAmountMinor, chargeRequestId, nativeRequestId, nativeReceipt, nativeReceiptSha256/nativeSequence, and quotaAtDecision. Native fields are null for pure reserve/release/denials; `chargeRequestId` links eligible refund to its committed charge. `effectAmountMinor` names actual policy/journal amount even when commit/release requestAmountMinor is0. Rejected decisions have effectAmountMinor0. Embedded native receipt is a synthetic journal receipt, not authentication, service-quality proof or chain finality.

Statuses: RESERVED/RELEASED/COMMITTED/REFUNDED/REJECTED. Business rejections are durable receipts (CLI exit0 means request resolved, not financial success). Invalid wire/scope => INVALID/exit2; changed identity => CONFLICT/exit4; incomplete/timeout/I-O/busy/in-progress/stale worker => UNKNOWN/exit5; journal/control inconsistency => HOLD/exit6. Missing output or killed process is UNKNOWN until the saved request is resolved. `inspect` is non-dispatching: it returns the exact terminal response or UNKNOWN plus pending state/fence/lease expiry/native ID. `recover` can dispatch only the saved plan/identity after a valid claim. It never invents a new ID. `status` is current aggregate quota/reconciliation; quotaAtDecision in a saved receipt is historical and must not replace live status.

## Two-store recovery

The control DB and native journal are independent files/transactions. Persist intent/immutable plan and capacity allocation first, invoke unchanged native idempotent journal with deterministic request ID, require the actual stored native row to match the returned receipt, then finalize accounting+receipt together in the control DB. Missing/forged/hash-consistent-but-unobserved response cannot finalize. UNKNOWN holds capacity and pending refund entitlement. Persistent fence increments/expiry prevent old workers finalizing; an already-dispatched stale call can only replay the same native identity. New worker recovery resolves that exact effect once.

Reconciliation reads actual native canonical posts/receipts and control plans. Unplanned/conflicting effects or missing confirmed native effects cause HOLD. Control-DB loss is not repaired by creating a new budget over an old journal. No global cross-file transaction, power-loss guarantee, distributed-host lease clock, hostile-file tamper proof or backup/restore certification is claimed. Tests inject logical time for expiry cases explicitly; they also kill held owned processes at14 actual protocol/storage boundaries. Native internal crash hooks were not exposed/rebuilt.

## Consumer vectors and compatibility

`examples/positive-negative-transcript.json` is generated from an actual synthetic store/native journal: reserve125, commit125, reject refund126, accept refund125, final quota restored. All receipt/digest bytes are frozen in `manifest.json`. `negative-wire-vectors.json` supplies fixed invalid/conflict cases. A local C# consumer reads the same exported JSON and verifies canonical request/receipt/native digests and scope.

G2 fixture/API conformance is tested locally. **G3 and G6 adoption/compatibility are not verified**: their owners must accept this exact contract/version/digest. No code or fixture in either consumer repository changes automatically. bindingDigest is supplied content identity; it is not a cryptographic proof that the requested service ran or the output is good. AI/network/payment/finality work is outside this delivery. All new validation is local; CI/publication remains forbidden.
