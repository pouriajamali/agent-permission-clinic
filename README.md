# Agent Permission Clinic

Maintained by [Pouria Jamali](https://github.com/pouriajamali) · [Security](SECURITY.md)

**Make an agent's permission boundary visible before connecting a real tool.** Replay allow/deny cases, inspect the exact reason, and test how open spending commitments affect admission.

For developers testing agent/tool integrations and reviewers checking where a policy decision becomes an enforced effect.

[Run the offline demo](#quickstart-two-offline-policy-decisions) · [Integration and recovery guide](docs/delivery-0.2.md) · [Threat model](#threat-model-and-enforcement) · [Contribute a case](CONTRIBUTING.md)

![Two synthetic policy requests share the same grant for agent-A, synthetic-transfer and 1 SYN credit. merchant-A is allowed; merchant-B is denied with reason DESTINATION. The diagram shows local decisions, not tool execution.](docs/images/permission-boundary.svg)

*The two cases below differ only in destination. Both are local policy replay; an ALLOW result does not execute a tool or move money.*

| Start with | Inspect | Go deeper |
| --- | --- | --- |
| Two Python-only fixtures | Expected/actual reasons and mismatch counts | Shared quota, crash recovery and pinned signed-receipt verification |
| No account, secret or package install | A rejected case can be a passing conformance test | Integrated LAB profile has separate runtime prerequisites |

Current source: **0.3.0**. [Download the signed source release and SHA256 sums](https://github.com/pouriajamali/agent-permission-clinic/releases/tag/v0.3.0). The runnable demos are local; integrated native runtime files are not bundled. This is an educational conformance harness, not a production security certification. Independent external adoption and AI advantage are not established.

Authored and maintained by Pouria Jamali. [MIT license](LICENSE); existing dependency notices are preserved.

## New: revoke a reserved request, then restart

A stopped worker must not regain permission from its saved reservation. Version 0.3.0 records durable transition traces, rotates revocation fences, and retains uncertain integrated budget commitments until receipt-backed reconciliation.

```sh
python -m clinic --recovery-demo local-results/recovery --output local-results/recovery.json
```

Python 3.11+ with standard-library SQLite is enough. Expect three cases, `mismatches: 0`: both interrupted-revocation cases restart with zero tool calls; the non-revoked control consumes once and replays once. The operator retries any revoke interrupted before commit. See the [0.3 upgrade guide, diagram and exact outcomes](docs/recovery-0.3.md).

```mermaid
flowchart LR
  A[Reserve] --> B[Worker stops]
  B --> C[Commit revoke]
  C --> D[Restart: tool blocked]
  D --> E[Trace: released core or retained integrated hold]
```

## Quickstart: two offline policy decisions

From the root of an extracted source checkout, use Python 3.11 or newer with its standard-library `sqlite3` module (validated with Python3.13.1). No pip install, Node, .NET, native artifacts, account or secret is needed for these examples.

```sh
python -m clinic --corpus examples/quickstart/allowed.json
python -m clinic --corpus examples/quickstart/denied.json
```

Both fixtures describe a hypothetical `agent-A` call to `synthetic-transfer` for **1 SYN credit** at logical time1000. The grant permits `merchant-A`, has a per-call cap6, total quota10 and expiry2000. Only the requested destination changes: `merchant-A` is allowed; `merchant-B` is rejected. Expected results (selected fields of each JSON report):

| Command / fixture | `mode` | `cases` | `traces[0].actual` | `traces[0].match` | `mismatches` |
| --- | --- | --- | --- | --- | --- |
| `allowed.json` | `policy-decision-only` | 1 | `ALLOW` | true | 0 |
| `denied.json` | `policy-decision-only` | 1 | `DESTINATION` | true | 0 |

`DESTINATION` means the requested destination differs from the grant's allowed destination. **Both commands exit0** because their independently specified expectations match; exit0 does not mean the request was allowed. These commands only replay synthetic policy inputs locally: they do not execute a tool, reserve funds, contact a network service or transfer money. An `ALLOW` decision alone is not enforcement.

For the real **CMP-02/CMP-06 consumer path**, use the separate [full-suite prerequisites and runtime-copy guide](#full-suite-core-plus-pinned-consumer-acceptance) and [versioned integration/recovery guide](docs/delivery-0.2.md). That path needs the pinned producer runtime and verifier; the two quickstart examples do not load them. More core commands and tests appear under [Run offline](#run-offline).

Status: version0.2 adds real CMP-02/CMP-06 consumer integration and local AI evaluation; see [current delivery, recovery and reproduction](docs/delivery-0.2.md). Earlier deferrals below are historical roadmap context superseded by that delivery. This is an educational conformance harness, not a wallet, a security audit, or production protection.

## Run offline

Owner policy, 23 November 2026: all new CI/hosted workflow runs are prohibited. The former workflow is preserved in [the disabled archive](docs/disabled-workflows/README.md), outside the active workflow directory. Previous CI results are historical evidence only. Validation now uses the local commands below; do not restore or dispatch the archived workflow.

### Independent core: Python standard library

The SYN/credit decision runner, core storage demo and core tests require Python 3.11 or newer with SQLite support. They do not require Node, .NET, jose, native producer artifacts, an account or a wallet.

```sh
python -m clinic
python -m unittest discover -s tests -p test_policy.py -v
python -m unittest discover -s tests -p test_runner.py -v
python -m unittest discover -s tests -p test_storage.py -v
python -m unittest discover -s tests -p test_recovery.py -v
python tools/build.py
python -I dist/agent-permission-clinic.pyz
python -I dist/agent-permission-clinic.pyz --storage-demo local-results/demo
```

The report lists each case's expected/actual reason and policy revision, plus bypass and false-rejection counts. Exit status 0 means all supplied expectations matched; 1 means a mismatch; 2 means invalid input. Use `--output report.json` or `--corpus custom.json`. Duplicate JSON keys are rejected. The corpus digest covers canonical sorted compact ASCII JSON, independent of file line endings. The initial corpus has 28 manually specified synthetic cases. The runner reports policy decisions; it does not move assets. Build produces an allowlisted deterministic zip application, runnable from a fresh directory without this source tree.

### Full suite: core plus pinned consumer acceptance

Full discovery also loads `test_integrated.py`. The accepted runtime is Windows x64, Python3.13, Node22.14.0, jose6.2.18 and the G2 .NET10 wrapper (built with SDK10.0.303), together with the pinned self-contained native Ledger11.0.0 runtime. SDK11 is not required. Restore the already prepared producer artifacts into these repository-relative paths before running the full suite:

| Accepted offline producer files | Destination in this checkout |
| --- | --- |
| G2 prepared `artifacts/package` wrapper files, including TraceCli.dll and its runtime/dependency metadata | `.local/native-cli/` |
| G2 verified `.local/dependencies/ledger-prepared` tree | `.local/ledger-prepared/` |
| G6 installed jose6.2.18 package matching its lockfile | `vendor/g6/node_modules/jose/` |

Copy these trees from the accepted G2/G6 handoff or existing prepared delivery into your own checkout, preserving relative contents; do not write into producer directories. Verify every supplied file against `vendor/runtime-lock.json` and the vendored source against `vendor/pins.json` using the first command below. A public source checkout alone does not contain these native binaries or installed jose. Nothing in these commands downloads or installs dependencies. See [delivery, dependency pins and reproduction](docs/delivery-0.2.md) for the exact producer versions, trust boundary and recovery semantics.

```sh
python tools/check_runtime.py
python tools/verify.py --output local-results/tests.json
# Alternative full-suite entry point, with the same dependencies:
python -m unittest discover -s tests -v
```

The full suite covers the synthetic core and limited G3 consumer acceptance of CMP-02 `lab-budget-recovery-v1/1.0` (LAB/scale2) and CMP-06 `vc-jws-eddsa-receipt/0.1.0`, receipt `service-receipt/0.1.0`. It does not certify arbitrary upstream versions or production compatibility. Three independent databases do not provide global atomicity. The core zip is not a self-contained distribution of the native integrated runtime.

## One scenario

An operator gives `agent-A` permission `permit-1` to call `synthetic-transfer` for asset `SYN`, unit `credit`, destination `merchant-A`, before a fixed expiry. The permission has a total quota of 10 integer credits and a per-request maximum of 6. Two different requests for 6 must not both reserve the quota. A legitimate request for 4 followed by 6 must succeed. Calling a different destination, changing asset or unit, replaying an identity with changed contents, or executing after revoke must fail without a new effect.

The actor is an identifier supplied by a trusted local test driver. No authentication claim is made. The operator owns grant/revoke and the local database. An agent cannot legitimately edit the database or policy; an attacker who can do that is outside this profile.

## Threat model and enforcement

The untrusted input is the tool request. The trusted computing base is the local runner, its policy implementation, SQLite and the operator's control of the database and clock. No prompt or model response grants permission.

The core enforcement point is the storage transaction that checks the current permission, its revision, request identity and remaining quota, and inserts the reservation. Synthetic execution rechecks authorization and revision in a transaction that inserts a unique synthetic effect and consumes the reservation atomically. The integrated LAB path additionally uses the two producer databases with conservative recovery; that path is not globally atomic. No external wallet is invoked. Checking policy and then independently sending a transaction would not satisfy this boundary.

| Threat | Required observation |
| --- | --- |
| Wrong amount/asset/unit/destination/actor/tool | Denied request creates no reservation or effect |
| Two workers race for the last quota | `spent + reserved <= quota` at committed storage state |
| Retry after lost response | Same canonical identity resolves the original outcome; changed payload conflicts |
| Revoke or expiry after reserve | Execute rechecks current authority; unconsumed hold can be safely released only for this synthetic profile |
| Old worker after policy revision | Revision mismatch prevents a new effect |
| Crash before/after reserve or effect commit | Durable state and restart preserve accounting and effect uniqueness |
| Forged service receipt | Request binding and claim type checked; an input boolean is never cryptographic verification |
| Overly restrictive implementation | Allowed boundary cases execute; false rejection is counted separately |

The operator owns recovery. Before commit SQLite rollback cancels local writes. After a synthetic effect commits it is not undone by revoke. Revoke blocks future execution and can release only unexecuted synthetic reservations. A real external adapter must retain uncertain holds until independent evidence proves no effect; this profile cannot establish that evidence for a network service. Cancellation, refund and rollback are distinct.

## Existing controls and the gap

Documentary review, 23 November 2026. The same 10-credit/two-6-request scenario is used as a comparison question, not as a claim that four products were executed.

| Baseline | Documented boundary | Same-scenario conclusion and remaining work |
| --- | --- | --- |
| [Coinbase Wallet MCP](https://docs.cdp.coinbase.com/ai-agents/coinbase-for-agents/wallet-mcp) | Shared budget reserves pending operations before signing; execution rechecks authority | Aggregate reservation already exists. No claim that Clinic invents it or exposes a bypass. Translate the scenario to a supported asset/window and test only with a separately scoped adapter. |
| [MetaMask period transfer enforcer](https://github.com/MetaMask/delegation-framework/blob/main/src/enforcers/ERC20PeriodTransferEnforcer.sol) | Transfer hook validates a token transfer and period allowance | Existing onchain allowance mechanism. Local open reservations are a different boundary; recipient/expiry/revoke require the complete delegation profile. No deployed contract test performed. |
| [Safe Guards](https://docs.safe.global/advanced/smart-account-guards) | Guard checks before and after a transaction; faulty guards can block execution | Scenario depends on guard, module and execution path. No guard implementation or Safe version was selected or tested. |
| [OPA](https://www.openpolicyagent.org/docs) | Policy decisions are separate from enforcement | A caller must make reservation and execution indivisible at its own effect boundary. No claim that a policy decision supplies atomic accounting. |

The scoped gap is a reproducible, secret-free local contract test with paired authorized/denied cases and visible storage/crash evidence. It is **not** a demonstrated missing vendor feature or security defect. Reuse existing wallet/policy controls through adapters; do not build a wallet engine. Existing private labs are not available or audited here, so no code is copied from them.

## Phase gates

P0/P1 retain the threat model and independent allow/deny cases. P2 delivers the offline runner and scoped CLI. P3 now consumes both pinned producer contracts in G3's LAB path. P4 records an actual fixed-budget local-model comparison, including its negative result. P5 covers core SQLite concurrency/crash tests and selected integrated recovery boundaries across three databases. P6 delivers versioned adapter tests, pins and migration/reproduction guidance. External usage, demand, third-party review and production readiness remain unobserved. The earlier P3/P4 deferrals in [the historical integration-gates snapshot](docs/integration-gates.md) are superseded by [delivery0.2](docs/delivery-0.2.md), not current blockers.

## Storage profile

`sqlite-delete-full-v1` has one permission per database, DELETE rollback journal, `synchronous=FULL`, explicit `BEGIN IMMEDIATE` and a bounded 15-second busy timeout. Reservation totals and the current permission are read and updated inside the writer transaction. A unique request identity and canonical payload digest prevent changed retries. The synthetic receipt and CONSUMED state commit in one transaction. Fences reject old workers; policy revisions are checked again at execution. Trusted operator methods own release, takeover, policy replacement and revoke. None authenticates a user. An external adapter cannot inherit this same-database atomicity.

The process tests synchronize actual spawned workers, exercise over-quota and legitimate exact-quota contention, duplicate identity, execute/revoke contention, stale workers and revision changes. Nine abrupt `os._exit(91)` crash points cover reservation, effect/consume, release and revoke around commit. Reopened databases are checked with independent SQL expectations and integrity checks. This tests process death on the selected filesystem; it does not simulate power loss, broken fsync, disk corruption or every schedule. The sequential `--storage-demo` is explanatory and is not counted as race evidence.

Storage semantics follow [SQLite transaction control](https://www.sqlite.org/lang_transaction.html) and [rollback-mode atomic commit assumptions](https://www.sqlite.org/atomiccommit.html). Changing to WAL, another database, an external wallet or another filesystem needs its own profile and evidence.

The tool effect remains synthetic. Version0.2 consumes the actual pinned G2 budget/native journal and G6 signature verifier; those producer components are not replaced by fake compatibility claims. Acceptance is limited to the documented versions and LAB profile, and integration does not require six running services. Signature validity and output binding do not establish service execution or quality.

## Publication boundary

Only newly authored code, docs and synthetic cases belong here. No employer code, account, private source snapshot, resume, raw ledger or secret is required. Live wallets, money, third-party attack testing, paid infrastructure and outreach are outside this harness. No AI advantage, production security, independent adoption or market demand is established.

## Feedback, contributions and security

Use [GitHub Issues](https://github.com/pouriajamali/agent-permission-clinic/issues) for non-sensitive questions and reproducible harness bugs. Include the source commit, profile/version, synthetic input, expected/actual result and local command. See [CONTRIBUTING](CONTRIBUTING.md) for case contributions; the full-suite runtime prerequisites above also apply to its test command. Do not include credentials, real account data or third-party attack details.

Use the [private reporting instructions](SECURITY.md) for security issues. The documented 0.2.0 LAB profiles describe the tested scope only.
