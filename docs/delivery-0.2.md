# G3 0.2 consumer delivery

This document supersedes the earlier P3/P4 deferral snapshot in integration-gates.md. G3 now consumes G2's CMP-02 `lab-budget-recovery-v1/1.0` and G6's actual `vc-jws-eddsa-receipt/0.1.0` verifier, receipt `service-receipt/0.1.0`, jose 6.2.18. Producer code remains byte-pinned under vendor with original MIT notices. G3 does not own these components. API2 trace/service declarations are not substituted for budget v1 or signed receipts.

## Explicit profiles and identity

Original SYN/credit fixtures remain unchanged. The new G3 LAB profile authorizes agent-A, synthetic-transfer, merchant-A, permission permit-1, integer LAB minor units at scale2, per-request600, total1000. This is an explicit additional profile; no SYN conversion exists. The operator controls local grant, policy revision, expiry, revoke, takeover and refunds. Actor names/fences are not authentication. Trust the operator, expected context, local clock, database permissions and pinned dependencies. The adversarial surface is request/proof input; model output has no authorization capability.

Permission identity differs from request identity. The full request and original signed token/trust context are persisted before external reservation. The canonical envelope digest binds both. Existing identity with changed content conflicts; an existing completed identity resolves a receipt without a second tool call. Public Ed25519 keys and test-signed tokens use ephemeral synthetic issuers; private keys are never saved. Signature validity, matching request/output/charge, issuer assertions of service execution and output quality remain separate axes.

The CLI envelope is authored by the trusted local operator, including expected context, issuer/key configuration and logical test clocks. It is not an authenticated public service. An actual agent-facing adapter must keep those operator inputs separate from the agent-supplied request/token; letting an agent select its own trusted key or expected context invalidates this threat model.

The recorded fixed-budget model comparison produced12/12 exact reasons for the rule and0/12 for SmolLM2-135M-Instruct-Q4_K_M,96 generated tokens total and12.690 seconds including startup, with zero external inference fee. This is an unfavorable strict-format result on a small authored set, not a semantic accuracy estimate or a benefit claim.

## Execution and recovery

G6 performs real signature, trust/expiry/revocation, full binding and output-byte checks before admission. G3 checks its policy and takes a durable local reservation, then the real G2 Budget reserves/commits using deterministic operation identities. G3 checks the exact returned receipt UTF-8 bytes/digest and canonical request identity, retains those bytes, then rechecks its current policy/revision/fence at the same-SQLite synthetic tool effect boundary. Invalid/untrusted/expired/revoked/binding-mismatched/unsupported receipts, wrong policy or UNKNOWN/HOLD return zero tool calls. A repeated saved proof resolves the same request; it does not grant authority to a different request or permission. G6's memory replay store is not used or described as durable: G3 owns its persisted envelope/nonce uniqueness and effect identity.

There are three databases: G3 permissions, G2 coordinator, native journal. There is no global atomic commit. If G2 commits and G3 crashes or subsequently rejects a revoked/expired grant, the charge may remain while the tool has not executed. Recover the original identity from saved evidence; never invent a new request. The operator may compensate with an explicit native refund, not automatically erase a consumed tool effect. UNKNOWN/HOLD keep capacity. A refund is observed durably in the producer first, then G3 restores its local quota; interruption in between is conservative and the same refund ID repairs it. Release is accepted from the producer before local release. Do not reuse this protocol for an external wallet without a separate uncertainty/effect-boundary design.

## Offline reproduction

Python3.13, Node22.14 and .NET runtime for the producer wrapper are used. Source-vendored bytes are in vendor/pins.json. Native wrapper/prepared ledger and installed jose are supplied offline under the paths in vendor/runtime-lock.json. Obtain them from the pinned G2 producer delivery and G6 jose lock; do not install arbitrary replacements. Copy runtime files into the matching paths in this repository, then run:

```sh
python tools/check_runtime.py
python tools/verify.py --output local-results/tests.json
python tools/session_cli.py create local-results/session
python tools/session_cli.py run local-results/session example.json
python tools/session_cli.py recover local-results/session taskA
python tools/session_cli.py refund local-results/session taskA refundA 600
```

`example.json` contains `request`, `proof` and optional trusted test clock `now`. Tests generate signed synthetic examples with clinic.integrated.fixture. `prepare` reserves without executing; `cancel` releases a held identity. The original `python -m clinic` and core zip CLI stay secret-free and independent of native dependencies. The integrated source CLI requires the checked runtime, not six services. A core zip is not a self-contained native-integrated distribution.

## P0–P6 and evidence limits

P0 threat model and P1 independent paired expected cases are retained. P2 source/core CLI input handling is preserved. P3 consumer tests now call both real components. P4 runs a fixed12-case newly authored policy-reason holdout with a small CPU-local model and a deterministic checker; labels and prompts are frozen before inference, with no tuning. Strict exact output is scored, not inferred from prose. No advantage or population-level accuracy is established. P5 tests real process contention, six new cross-store abrupt exits (including refund), plus the previous nine local SQLite crash points; process death is not power-loss/storage-corruption certification. P6 versioning, migration guidance, pins, public contribution path and adapter tests are delivered. Independent external use, community demand, domain review and production readiness remain unobserved; they are not fabricated completion criteria. The LAB profile is directly requested by the owner for this consumer acceptance.

Hosted CI is forbidden; only local tests run. All previous CI records are historical. No tag, GitHub Release, unrelated PR, production transaction, outreach or private-data publication is part of this delivery.
