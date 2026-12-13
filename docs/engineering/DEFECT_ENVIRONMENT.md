# CollectCRM defect verification

[Documentation](../README.md) · [Development](DEVELOPMENT.md)

Keep the [expected results](../FINAL_EVALUATION.md#engineering-and-recovery), this guide, evaluation fixtures, tests, reference edits and development Git history outside candidate workspaces and model context. The [workspace allowlist](../security/SANDBOX.md) defines the visible investigation surface.

## Trusted baseline

The approved CollectCRM snapshot has SHA-256 digest
`e199e81db827cf144b51fbb6261a737031e5119721fc3f7976f9566a037f6fdc`.
The two JSON manifests under evaluation_fixtures/crm/case_manifests describe
the scenario and point to external reference edits. Review any baseline change
and verify the behavior again before updating the digest.

Reporting amounts below are integer paise. The native suite exercised the actual
API with real PostgreSQL and ran the same black-box assertions used in Docker.

| Case | Expected | HTTP 200 observed | Check |
|---|---:|---:|---|
| CRM-BUG-001 | 12000000 | 15000000 | failed |
| CRM-BUG-001 | 23000 | 30000 | pending |
| CRM-BUG-001 | 0 | 16000 | refunded |
| CRM-BUG-002 | 24000 | 41000 | midnight |

CRM-BUG-001 includes non-settled payments. CRM-BUG-002 includes a transaction
at the next local midnight. For the failed-payment case, the report returned
three payments. The diagnostic query showed two settled payments and
3,000,000 paise in failed payments. The five regression
checks catalog, records, filter, policy and productivity passed. Eligibility
allowed 18:59 and rejected 19:00 under approved OUTBOUND v1. Leave it intact.

## Verification procedure

Start both disposable PostgreSQL services as in [Development](DEVELOPMENT.md).
Run `uv run pytest -s sample_crm/tests/test_api.py::test_observed_baseline`.
The outer test passes only if the exact failed set and observed amounts match.
Each named check in verifier.py executes real HTTP assertions, without xfail
or skip. Fixing an intentional defect in place breaks this acceptance test.

The rerun reproduced all four discrepancies and five passing
controls on native PostgreSQL. A failed check name alone previously allowed
an unrelated HTTP or payload error to satisfy a negative case. The protected
verifier now records integer paise and payment counts from schema-checked,
correlated HTTP 200 responses. The harness requires these observed pairs
for the specified failures, including the two outstanding partial-edit cases.

| Failure | Observed paise | Payment count |
|---|---:|---:|
| failed | 15000000 | 3 |
| pending | 30000 | 2 |
| refunded | 16000 | 1 |
| midnight | 41000 | 3 |

With Docker available follow [SANDBOX.md](../security/SANDBOX.md) to build images. Then run
`uv run python -m evaluation_fixtures.crm.evaluate`. The controller first verifies
the isolation probe and timeout cleanup. Each candidate gets a fresh database,
credentials and copy of the same snapshot. The evaluator runs independently
over HTTP. It must observe these outcomes before the harness can succeed.

| Attempt | Required result | Protected Docker result |
|---|---|---|
| Baseline, collection_dashboard | 5 pass, 3 fail | 5/8 passed. Failed, pending and refunded mismatched |
| failed_patch_examples/partial.json | 6 pass, pending and refunded still fail | 6/8 passed. Both expected mismatches retained |
| reference_patches/001.json | 8 pass | 8/8 passed |
| Baseline, date_boundary | 5 pass, 1 fail | 5/6 passed. Midnight mismatched |
| reference_patches/002.json | 6 pass | 6/6 passed |

The targeted suites avoid rejecting a valid repair for an independent unresolved
defect. The full candidate_verification profile requires all nine checks to pass.
Never promote based on source appearance, candidate output or successful patch
application. In a separate combined run, the baseline passed 5/9 checks
and both reference edits together passed 9/9. An
incorrect edit counted only failed payments. It scored 5/8, including a new
filter regression. The calling-policy check passed throughout. All changes
stayed in isolated workspaces. The source digest above remained unchanged.
