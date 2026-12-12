# ResolveCore provider configuration

For engineering, consult the [task allocations](MULTI_MODEL.md) and
[preflight instructions](../guides/DEMO_RUNBOOK.md). The generic default run limits
are insufficient for the protected repair path. Use only authorized
per-run settings within the same overall campaign. Optional settings include
allocations by task, guard_revision, guard_policy and quota_wait_seconds.
The local preflight requires no key and performs no provider request.
For a daily block it reports each constrained model's remaining daily request
and unit balances, the required engineering allocation and the earliest local
UTC estimate across those constraints. Imported usage expires on its recorded
schedule. Individual calls roll off after 24 hours. A null time means that
waiting alone cannot satisfy a configured limit. A reported time assumes no
other usage. Check all constraints again before dispatch. The CLI does not
automatically retry or reserve capacity.

`provider-check` evaluates settings without contacting Groq. The default is
disabled even with a key present. A scoped Free-plan check needs the Groq
provider, matching model profile and organization, private credential, live
flag, Free-plan confirmation and synthetic-only scope. A positive result
does not authenticate the credential or guarantee quota. The studio and
preview explicitly disable inference. Use the [normal operator path](../guides/INSTALLATION.md)
for authorized live work and preserve the original absolute ledger.
The live flag and confirmed Free plan remain mandatory for actual inference.

## Groq readiness and accounting

The process environment takes precedence over the ignored `.env` for `GROQ_API_KEY`. Restart the scoped API and worker after a change and check that the driver uses the same absolute ledger, campaign, model profile and issue scope. The live check found no overriding key. On the evaluations page, administrators can read the current process configuration, last catalog result for that credential, latest model response, balances and engineering preflight. Refreshing reads the local ledger. The historical tables remain fixed. A credential without a matching check is unverified. A catalog request consumes one campaign slot even if it fails.

[Groq limits](https://console.groq.com/docs/rate-limits) and [project restrictions](https://console.groq.com/docs/projects) can differ from local headroom. ResolveOS conservatively pools rolling usage by model across keys and accounts in the original Groq ledger. Campaign ceilings apply separately. The application organization controls access to synthetic data. It cannot identify the Groq organization. No provider scope was returned for the new key, so no account split or migration was made. The local daily budgets for this run retain a 10% margin, leaving 180,000 units per generative model and 450,000 for Prompt Guard before usage.

The reviewed usage export contained 159 distinct requests across two key IDs and one project. The first 51 matched the legacy import. The other 108 matched later calls, including reported counts on all 104 successes. No duplicate import was found. Earlier estimates held full reservations on errors. The export measured 192,796 input plus 8,814 output tokens, including 56,455 tokens on 19 HTTP 400s. Before the live run, 397,936 estimated units became 201,610 metered units plus a 32,000-unit hold for an interrupted 120B reservation.

The [reconciliation tool](../../evaluation_fixtures/agent/reconcile.py) checks the reviewed export digest and original ledger data. The CSV was available for validation and dry run but unavailable at application time. The operator applied the previously verified measurements from the pinned plan. Seven idempotent audit entries adjust rolling reads while retaining the original counters, expirations, unresolved usage and campaign history. No CSV or key is included here.

Four historical Qwen failures were recorded as `json_validate_failed`. [Earlier traces](../evaluation/AGENT_EVALUATION.md) include 20B validation and tool-use errors. The export lacks response bodies for the 11 historical 20B and four 120B rejections. Their individual causes remain unresolved. Successful structured responses with these models and short failed completions give no basis to attribute all failures to output limits, reasoning settings or one schema field. Diagnostics preserve provider error categories and distinguish HTTP 429 from invalid requests.

## Linked investigation recovery and independent checks

Groq lists [Qwen 3.8 27B](https://console.groq.com/docs/model/qwen/qwen3.8-27b) with JSON Object Mode and [strict structured output](https://console.groq.com/docs/structured-outputs). The two observed rejections came from strict mode with a 500-token ceiling and UUIDs in the schema. They identify no specific failing field. Evidence verification now uses a flat object containing four required arrays of strings. A deterministic map orders the original action UUIDs and assigns short source keys per decision. All visible observations remain available to check for contradictions. Only cited keys can count as support. Qwen runs independently with reasoning effort set to none, a 512-token response ceiling, no tools and no streaming. The focused check used strict mode first and JSON Object Mode on a format retry. After a second observed strict-mode failure on the simplified shape, linked evidence recovery uses JSON Object Mode first and can try strict mode once for malformed output. All attempts count against the same resolution budget. The retry preserves the evidence and reviewer. Patch assessment retains its separate digest-bound report and checks.

The focused preflight checks Prompt Guard and Qwen, including their planned shared daily demand. It also keeps the complete fresh engineering allocation available in the campaign. This limited result grants no authority to run engineering. An ambiguous routine decision still requires escalation to the larger model.

The scoped operator runs `evaluation_fixtures.agent.reviewer` with explicit live opt-in and the campaign name. The [control inputs](../../evaluation_fixtures/agent/reviewer.py) exercise a supported quantity and a contradictory quantity, with one shared screening of all synthetic facts. They use the production session ledger. Only a validated positive and an explicit negative finding count. Refusals, missing support and invalid JSON cannot pass as the negative control.

For this issue the first campaign stays at 80 requests and 250,000 reserved units. The absolute `recovery_stop` of 47 includes the 17 previous requests. The second campaign has its own 80 requests and 250,000 units with `protect_repair` enabled. Both use the original absolute ledger. The initial combined daily forecast includes up to four control requests, 30 for recovery and a 66-request engineering minimum. The forecast is a capacity check, not a debit. Every actual call rechecks its own campaign and the shared rolling windows. The original campaign cannot spend the new engineering allocation.

The authenticated owner confirms a new recovery dispatch for the same issue and recorded escalation using `RESOLVEOS_FLOW_RECOVERY_RUN`. Use the original campaign with `repair_campaign` identifying the new one. Inspect the resulting handoff before switching the scoped API and worker to the second campaign for separate owner-confirmed engineering. Never move a running resolution across campaigns. See the [evaluation](../FINAL_EVALUATION.md) for measured results.

## Campaign accounting

The [earlier campaign](../evaluation/VERIFICATION_NOTES.md) exhausted its allocation. The [dashboard runs](../FINAL_EVALUATION.md) have separate campaign caps and share rolling limits.
Each reservation including screening and retries consumes a request slot.
Campaign token accounting retains at least the full input plus output
reservation even after a cheaper response. Rolling model accounting separately
uses reported usage when present. Preserve the ledger. Bounded waits for
local minute limits and observed provider limits must fit the active deadline.
See [authorized evaluation](../guides/DEMO_RUNBOOK.md) for the isolated repair mode,
secondary investigation route and no-tool clarification probe.

The provider defaults to disabled. ResolveOS login, issue services, retrieval and the local contract suite work without provider credentials. Missing model, organization, key, positive prices or spend cap prevents chargeable starts and resumes with provider_unavailable. There is no production fallback model. The protected test fixture is injected by tests and cannot be selected through settings.

## Groq Free multi-model profile

This profile is opt-in for a designated organization containing only
reviewed synthetic data. It is available through Runtime, the API and
the operator CLI. The default remains disabled. Configuring Groq never
enables the OpenAI client. Check the organization plan in the
[Groq billing console](https://console.groq.com/docs/billing-faqs) first.
The adapter cannot force a paid account onto a free tier or inspect
its invoice. Do not enable it if the plan is unknown or chargeable.

Use one authorized key through GROQ_API_KEY. Keep secrets out of Git,
command arguments, logs and provider prompts. Use a private environment
or the ignored local .env for the application and disposable evaluations.
The CLI checks settings before requesting hidden input. It removes the
variable from its process before starting disposable fixtures. CI does
not supply this key. Do not export credentials to untrusted subprocesses.

| Variable | Required value or purpose |
|---|---|
| GROQ_API_KEY | The single authorized secret, distinct from OpenAI credentials |
| RESOLVEOS_LLM_PROVIDER | groq_free |
| RESOLVEOS_LLM_MODEL | groq-multi-v1, a pinned profile identity persisted on the run |
| RESOLVEOS_LLM_ORGANIZATION | Authorized synthetic organization UUID |
| RESOLVEOS_LLM_CRM_ORGANIZATION | Same UUID only when permitted to disclose synthetic diagnostic data |
| RESOLVEOS_LLM_LIVE_EVAL_ENABLED | true enables the external profile |
| RESOLVEOS_LLM_CONFIRM_FREE_PLAN | true after verifying the billing plan |
| RESOLVEOS_LLM_SYNTHETIC_ONLY | true attests that every visible source is approved synthetic material |
| RESOLVEOS_LLM_OPTIONS | Optional JSON object with host ledger, thresholds, budgets, routes and quota overrides |

All three flags are required. An operator assertion does not detect
private content automatically. Review the organization, retrieval sources
and role grants first. Runtime rechecks active permissions and scope.
Use the existing development generator for database and authentication
values. The example file is a list of variable names with empty values.

Replace the ledger placeholder with the approved absolute path on the operator host. Escape Windows backslashes in JSON or use forward slashes. Keep the ledger name
stable across process restarts and share its absolute path across workers.
Quotas are four integers in RPM, RPD, TPM and TPD order. Supplied values
override only those specific model entries. The remaining defaults,
calibration, compatible routes and budget semantics are documented in
[the model matrix and resource guide](MULTI_MODEL.md).

```json
{
  "ledger": "<absolute-path-to-existing-ledger>",
  "calls": 8, "tools": 8, "retries": 2, "seconds": 120,
  "scans": 32, "assessments": 3, "timeout": 25,
  "reserve": 0.10, "cache_seconds": 120,
  "routes": {"planning": "openai/gpt-oss-120b"},
  "quotas": {"openai/gpt-oss-safeguard-20b": [3, 1000, 2000, 200000]}
}
```

Use provider-check to inspect local readiness without a network call.
For a separately authorized verification run, the following commands
share one persistent campaign cap including retries. The disposable
driver sets its own reviewed scope and limits. It never accepts a live
tenant selector. The cases require the two local test clusters described
in [evaluation](../evaluation/AGENT_EVALUATION.md). The profile probes need no database
service. A completed CLI invocation can include negative evaluations,
so inspect its individual outcomes.

```powershell
uv run --locked python -m resolveos.agent provider-check
uv run --locked --group semantic python -m evaluation_fixtures.agent.live --live --confirm-free-plan --campaign approved_review --calls 24 --tokens 48000 --probes primary routine benign hostile safety risk verify contradiction
uv run --locked --group semantic python -m evaluation_fixtures.agent.live --live --confirm-free-plan --campaign approved_review --calls 24 --tokens 48000 --cases status injection
```

Use the fixed https://api.groq.com/openai/v1 chat completions endpoint.
The [strict JSON models](https://console.groq.com/docs/structured-outputs)
produce decisions and evidence reviews. Safeguard uses best-effort
structured output with mandatory local validation. Prompt Guard uses
the observed score contract. No native tools, third-party URLs, image
uploads or paid fallback are available. Calls include authorized content
and source IDs. Treat responses as untrusted data.

## Configure one approved organization for OpenAI

Run from the Git root in PowerShell. Supply an authorized model supporting the Responses API and strict structured output. Check the model's actual context window and input and output prices before entering them. Use a private terminal or a deployment secret manager. The snippet prompts for a masked key and leaves it in this process environment for child processes. Avoid shared shells, tracing and environment dumps.

```powershell
uv run --locked python -m resolveos.agent provider-check
$env:RESOLVEOS_LLM_PROVIDER = 'openai'
$env:RESOLVEOS_LLM_ORGANIZATION = Read-Host 'Approved organization UUID'
$env:RESOLVEOS_LLM_MODEL = Read-Host 'Approved Responses model ID'
$env:RESOLVEOS_LLM_CONTEXT_WINDOW = Read-Host 'Allowed context window in tokens'
$env:RESOLVEOS_LLM_INPUT_USD_PER_MILLION = Read-Host 'Input USD per million tokens'
$env:RESOLVEOS_LLM_OUTPUT_USD_PER_MILLION = Read-Host 'Output USD per million tokens'
$env:RESOLVEOS_LLM_MAX_COST_PER_RUN_USD = Read-Host 'Authorized USD cap for each run'
$key = Read-Host 'ResolveOS API key' -AsSecureString
$env:RESOLVEOS_LLM_API_KEY = [System.Net.NetworkCredential]::new('', $key).Password
Remove-Variable key
uv run --locked python -m resolveos.agent provider-check
```

For an approved synthetic CRM only, set `$env:RESOLVEOS_LLM_CRM_ORGANIZATION = $env:RESOLVEOS_LLM_ORGANIZATION`. This enables diagnostic data in provider input. Supply the separate demo credentials through the existing ignored .env.crm file. Only run on reviewed synthetic material. The adapter can transmit permitted issue text, retrieval snippets, IDs and observations off the machine. Regex checks have false positives and false negatives. Do not configure a provider for sensitive tenant data without a separate disclosure review.

OpenAI settings use the RESOLVEOS_LLM_ prefix. Environment variables override .env. The default CONTEXT_WINDOW is 64000, MAX_OUTPUT_TOKENS is 1200, TIMEOUT_SECONDS is 25 and MAX_RETRIES is 2. Provider-check validates settings locally. It cannot verify model access or price accuracy.

## Optional paid smoke test

Only after explicit authorization for a paid synthetic check, run this single-request test. It has no tools, no issue data, no SDK retry and the same preflight context and price checks. A successful response prints decision kind and reported token counts. The live flag applies to smoke. Starting a real investigation also sends paid requests when the provider is configured, independently of this flag.

```powershell
$env:RESOLVEOS_LLM_LIVE_EVAL_ENABLED = 'true'
try { uv run --locked python -m resolveos.agent smoke }
finally { $env:RESOLVEOS_LLM_LIVE_EVAL_ENABLED = 'false' }
```

Remove the session key after use with `Remove-Item Env:RESOLVEOS_LLM_API_KEY` and set `$env:RESOLVEOS_LLM_PROVIDER = 'disabled'`. Never commit real environment files. Ordinary CI sends no live requests.

## OpenAI gateway contract and usage

The official Python SDK targets the fixed OpenAI endpoint. The adapter requests [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) through Responses text.format with a strict object schema and store=false. The model chooses one typed action. CALL_TOOL includes a name and JSON argument string which the backend revalidates. No native provider-hosted tools, arbitrary base URLs, proxy inheritance, redirects or untracked SDK retries are used. OpenAI endpoint compatibility and quality remain unverified.

The preflight count is a conservative estimate of UTF-8 bytes for the instructions, final input including tool schemas and memory, and response schema, plus 512 for framing and safety. Output is reserved in full. The estimator is intentionally independent of tokenizer downloads. Eligible technical context is assembled to fit the remaining capacity. Context rejection can trigger a single reduced-capacity attempt. Mandatory overflow stops execution.

Usage includes estimated input, reserved output, prompt version, provider, model, latency, response ID, and input, output, cached and reasoning counts when supplied. Prices are operator inputs. The reservation uses the two configured rates per million and remains charged to the internal budget after failure. The journal also estimates usage cost from reported totals where available. No cache discount is assumed. Missing counts and prices remain unknown. Reservations, timeouts and cancellation cannot guarantee an exact external invoice.

Authentication failures, refusals, incomplete output and malformed responses are separate categories. Network failures, timeouts and server errors may retry within budget. A rate-limit response with Retry-After stops automatic retry. No request or raw SDK exception is written to progress events. See [execution](../engineering/AGENT_EXECUTION.md) and [evaluation](../evaluation/AGENT_EVALUATION.md).
