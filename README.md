<div align="center">
  <img src="src/resolveos/ui/mark.svg" width="58" alt="">
  <h1>ResolveOS</h1>
  <p><strong>An autonomous AI agent for product and engineering teams.</strong><br>
  Investigate unclear requests, test proposed fixes and track decisions through delivery.</p>
  <p>
    <a href="#quick-start"><img src="docs/assets/badges/python.svg" alt="Python 3.12"></a>
    <a href="src/resolveos/main.py"><img src="docs/assets/badges/fastapi.svg" alt="FastAPI backend"></a>
    <a href="src/resolveos/domain/schemas.py"><img src="docs/assets/badges/pydantic.svg" alt="Pydantic validation"></a>
    <a href="docs/architecture/MEMORY_ARCHITECTURE.md"><img src="docs/assets/badges/database.svg" alt="PostgreSQL with pgvector"></a>
    <a href="docs/security/SANDBOX.md"><img src="docs/assets/badges/docker.svg" alt="Docker sandbox"></a><br>
    <a href="docs/architecture/AGENT_ARCHITECTURE.md"><img src="docs/assets/badges/langgraph.svg" alt="LangGraph workflows"></a>
    <a href="docs/engineering/RETRIEVAL.md#local-provider"><img src="docs/assets/badges/minilm.svg" alt="MiniLM embeddings"></a>
    <a href="docs/intelligence/LLM_CONFIGURATION.md#groq-readiness-and-accounting"><img src="docs/assets/badges/groq.svg" alt="Optional inference with the Groq API"></a>
    <a href="docs/results/layout-regression.json"><img src="docs/assets/badges/status.svg" alt="Recorded local regression, 502 passed"></a>
  </p>
  <p>
    <a href="#demo-videos">Demo</a> ·
    <a href="#product-tour">Product tour</a> ·
    <a href="#tech-stack">Tech stack</a> ·
    <a href="#how-it-works">Workflow</a> ·
    <a href="#research-in-practice">Research</a> ·
    <a href="#architecture">Architecture</a> ·
    <a href="#five-scenarios">Scenarios</a> ·
    <a href="#evaluation">Results</a> ·
    <a href="#quick-start">Quick start</a> ·
    <a href="#documentation">Docs</a>
  </p>
</div>

## Demo videos

<p align="center">
  <a href="docs/assets/demo/ResolveOS-demo.webm"><strong>▶&nbsp;Full&nbsp;product&nbsp;tour&nbsp;·&nbsp;5:09</strong></a>
  &nbsp;&nbsp;
  <a href="docs/assets/demo/ResolveOS-intake.webm"><strong>▶&nbsp;Intake&nbsp;and&nbsp;assignment&nbsp;·&nbsp;0:44</strong></a>
</p>

[![Open the product tour. ResolveCore asks which reporting period to compare and offers to save a partial answer.](docs/assets/screenshots/clarification.png)](docs/assets/demo/ResolveOS-demo.webm)

**Watch the retry.** At **1:00** the first patch fails two checks. At **1:21** the workflow records why. At **1:35** compare the second patch with its test results.

[All chapters](docs/guides/EVALUATION_GUIDE.md#video-chapters) · Both recordings are silent and use synthetic accounts and recorded decisions. Download the WebM if GitHub shows a file page.

## Product tour

> **“The collection dashboard is showing incorrect numbers.”**

An operations lead can report this without knowing which query to check. ResolveOS asks which totals to compare and saves the evidence so the next owner can pick up the investigation.

### Sign in and review the dashboard

| [Sign in](docs/assets/screenshots/login.png) | [Team dashboard](docs/assets/screenshots/overview.png) |
|:---:|:---:|
| [![ResolveOS sign-in screen with empty email and password fields](docs/assets/screenshots/login.png)](docs/assets/screenshots/login.png) | [![Administrator overview showing pending reviews and recent issues](docs/assets/screenshots/overview.png)](docs/assets/screenshots/overview.png) |
| A team member signs in to a role-specific workspace. | **Needs attention** separates questions, reviews and decisions from recent activity. |

A reporter selects **New issue** and [describes the problem](docs/assets/screenshots/report.png) in their own words. An administrator [assigns an owner](docs/assets/screenshots/assigned.png). The [timeline](docs/assets/screenshots/timeline.png) keeps the investigation visible across sessions.

### Inspect a proposed repair

The [live investigation](#live-investigation) found a **₹30,000 gap** and stopped before diagnosis. These screens show a separate controlled exercise in which Docker tested two supplied edits against the same defect.

| [Engineering investigation](docs/assets/screenshots/investigation.png) | [Patch and verification](docs/assets/screenshots/verified-diff.png) |
|:---:|:---:|
| [![Engineering view with the investigation summary and both candidate attempts](docs/assets/screenshots/investigation.png)](docs/assets/screenshots/investigation.png) | [![Proposed change with protected test results and review pending](docs/assets/screenshots/verified-diff.png)](docs/assets/screenshots/verified-diff.png) |
| The first edit still counted pending and refunded payments. Reviewers can inspect the [failed checks](docs/assets/screenshots/failed.png). | The second edit passed all eight checks in Docker. A reviewer still has to approve that exact change. |

### Turn a feature request into a decision

| [Product requirements](docs/assets/screenshots/prd.png) | [Stakeholder conflict](docs/assets/screenshots/conflict.png) |
|:---:|:---:|
| [![Product requirements document for reducing manual reporting work](docs/assets/screenshots/prd.png)](docs/assets/screenshots/prd.png) | [![Two stakeholders requesting different customer export permissions](docs/assets/screenshots/conflict.png)](docs/assets/screenshots/conflict.png) |
| “We need AI” becomes a measurable goal to reduce manual reporting. Compare [document revisions](docs/assets/screenshots/revisions.png) before approval. | Operations wants all customers in an export. Security wants only assigned customers. Both positions remain visible until an authorized person resolves the conflict. |

<details>
<summary><strong>Follow the work through approval, delivery and mobile review</strong></summary>

| [Ownership and blockers](docs/assets/screenshots/tracking.png) | [Mobile approval](docs/assets/screenshots/mobile-approval.png) |
|:---:|:---:|
| [![Assigned work and a dependent ticket waiting for its prerequisite](docs/assets/screenshots/tracking.png)](docs/assets/screenshots/tracking.png) | <a href="docs/assets/screenshots/mobile-approval.png"><img src="docs/assets/screenshots/mobile-approval.png" width="160" alt="Mobile approval form asking for a decision and rationale"></a> |
| The worker tracks dependencies and sends [reminders](docs/assets/screenshots/notifications.png). The owner records delivery evidence and asks the reporter to validate it. | A reviewer can inspect the request and record a reason. The server rejects a decision if the underlying revision changes. |

[Approvals inbox](docs/assets/screenshots/approvals.png) · [Mobile overview](docs/assets/screenshots/mobile-overview.png) · [Knowledge and evidence](docs/assets/screenshots/knowledge.png) · [Evaluation dashboard](docs/assets/screenshots/dashboard_linked_recovery.png)

</details>

## Tech stack

| Where it runs | Technology | Why ResolveOS uses it |
|---|---|---|
| [Browser workspace](src/resolveos/ui) | NiceGUI, HTTPX | Present role-specific views and send actions through the authenticated API. |
| [Backend](src/resolveos/api) | Python 3.12, FastAPI, Uvicorn, Pydantic | Validate requests and structured decisions before services act on them. |
| [Agent orchestration](src/resolveos/agent) | LangGraph, PostgreSQL checkpoints | Pause for a human answer and resume the same investigation with its earlier context. |
| [Model gateway](src/resolveos/agent/routing.py) | Optional Groq inference, five model roles | Route simple and complex decisions separately and reserve capacity for safety and verification. |
| [Memory and search](src/resolveos/memory) | MiniLM, ONNX Runtime, pgvector | Find related reports even when the wording differs, alongside exact text matches. |
| [Persistence](src/resolveos/persistence) | PostgreSQL 17, SQLAlchemy, asyncpg, Alembic | Keep issues, revisions and audit events consistent as the database schema evolves. |
| [Identity and access](src/resolveos/auth) | Argon2, PyJWT, scoped permissions | Protect passwords and check the caller’s role, organization and access to the issue. |
| [Isolated execution](src/resolveos/sandbox) | Docker, Linux containers, Compose | Give each candidate its own workspace and keep protected checks outside the candidate. |
| [Testing and delivery](.github/workflows) | uv, pytest, Playwright, Ruff, Mypy, GitHub Actions | Lock dependencies, exercise real browser journeys locally and run static checks and tests in CI. |

[Dependency manifest](pyproject.toml) · [Locked versions](uv.lock) · [System design](docs/architecture/ARCHITECTURE.md)

## How it works

**Is a blocked call a bug?** ResolveOS compares the approved calling window with actual eligibility. A match supports a policy explanation. A mismatch warrants a technical investigation.

```mermaid
flowchart TD
    R[Business request] --> I[Gather evidence]
    I --> D{Enough support?}
    D -->|Missing facts| Q[Save question and pause]
    Q -->|Bound reply| I
    D -->|Yes| C[Classify and route]
    C --> P[Policy or product]
    C --> E[Repair and test]
    E -->|Retry| I
    P --> H[Human review]
    E -->|Verified| H
    D -->|Conflict or limit| O[Owner follows up]
    H --> O
    O -->|New evidence| I
    O -->|Delivery confirmed| V[Reporter validation]
    V -->|Disputed| O
    V -->|Accepted| L[Close and review lessons]
```

A reply resumes the saved investigation. Conflicts, missing permissions and exhausted budgets stay visible to the owner. New evidence can [reopen an issue](docs/product/ISSUE_LIFECYCLE.md) while preserving the earlier decision.

## Research in practice

Each row links a paper to the code it inspired and a result from a synthetic ResolveOS scenario. [Research notes and trade-offs](docs/intelligence/RESEARCH.md)

| Paper | In the code | What we observed |
|---|---|---|
| [CLAM](https://arxiv.org/abs/2212.07769) | [Check before asking](src/resolveos/agent/gates.py#L209-L239) | The [scripted run](docs/FINAL_EVALUATION.md#classification-clarification-and-evidence) blocked a repeat question and recovered the answer. |
| [MemGPT](https://arxiv.org/abs/2310.08560) | [Prioritize essential context](src/resolveos/memory/context.py#L111-L154) | [Compaction](docs/FINAL_EVALUATION.md#memory-and-comparisons) kept all six required entries. Other details remained retrievable. |
| [ReAct](https://arxiv.org/abs/2210.03629) | [Plan from tool results](src/resolveos/agent/planner.py#L77-L97) | Two [live CRM reads](#live-investigation) exposed a ₹30,000 gap. The cause remained unverified. |
| [Reflexion](https://arxiv.org/abs/2303.11366) | [Record a lesson before retrying](src/resolveos/agent/gates.py#L319-L341) | The [controlled retry](docs/results/layout-protected.json) passed after one reflection. Both edits came from fixtures. |
| [SWE-bench](https://arxiv.org/abs/2310.06770) | [Track fixes and regressions](src/resolveos/engineering/verification.py#L85-L94) | The [reference patch](docs/FINAL_EVALUATION.md#engineering-and-recovery) fixed three failing checks and kept five passing. |

## Architecture

ResolveOS is a modular Python monolith with a separate worker. Both the API and worker enforce permissions and record tool results. CollectCRM runs separately with its own database.

```mermaid
flowchart TD
    Human[Users and reviewers] --> UI[NiceGUI workspace]
    UI --> API[FastAPI services]
    API --> DB[(PostgreSQL and pgvector)]
    Flow[ResolveFlow worker] <--> DB
    Flow --> Core[ResolveCore]
    API --> Core
    Core --> G[Model router]
    Core --> M[ResolveMemory]
    M --> DB
    Core --> T[Registered tools]
    Guard[ResolveGuard] -.-> API
    Guard -.-> T
    T --> CRM[CollectCRM API]
    T --> Product[ResolveProduct]
    T --> Eng[ResolveEngine]
    Eng --> Box[Docker controller]
    Box --> Candidate[Isolated candidate]
    Box --> Check[Protected evaluator]
    Bench[ResolveBench] -.-> Core
    Bench -.-> Box
```

| Subsystem | Responsibility | Implementation |
|---|---|---|
| [ResolveCore](docs/architecture/AGENT_ARCHITECTURE.md) | Plans the next action, evaluates claims and checkpoints interruptions. | [Agent](src/resolveos/agent) |
| [ResolveMemory](docs/architecture/MEMORY_ARCHITECTURE.md) | Assembles scoped facts, prior answers and versioned sources with provenance. | [Memory](src/resolveos/memory) |
| [ResolveEngine](docs/architecture/ENGINEERING_ARCHITECTURE.md) | Locates relevant code, records hypotheses and checks each proposed edit independently. | [Engineering](src/resolveos/engineering) |
| [ResolveProduct](docs/architecture/PRODUCT_ARCHITECTURE.md) | Versions requirements, surfaces conflicts and gates dependent tickets on approval. | [Product](src/resolveos/product) |
| [ResolveFlow](docs/architecture/OWNERSHIP_ARCHITECTURE.md) | Leases work, tracks blockers and records delivery, validation and reopening. | [Worker](src/resolveos/flow) |
| [ResolveGuard](docs/security/SECURITY.md) | Enforces identity, tenant scope, tool permissions and resource limits across services. | [Auth](src/resolveos/auth) · [Gates](src/resolveos/agent/gates.py) |
| [ResolveBench](docs/FINAL_EVALUATION.md) | Runs operator-only evaluations and separates observations by evidence type. | [Runner](evaluation_fixtures/final) |
| [CollectCRM](docs/engineering/CRM.md) | Supplies synthetic business data, approved policy and two intentional defects. | [Application](sample_crm) |

<details>
<summary><strong>Which models run, and when?</strong></summary>

The [Groq router](src/resolveos/agent/routing.py) selects a model per task. One issue can use several roles. The offline demo makes zero provider calls.

| Role | Configured identifier | Typical job |
|---|---|---|
| Routine decisions | `openai/gpt-oss-20b` | Select a tool, propose a classification or ask a question. |
| Complex reasoning | `openai/gpt-oss-120b` | Plan an investigation, handle escalation or propose an edit. |
| Independent verification | `qwen/qwen3.8-27b` | Compare a claim with its cited evidence and flag contradictions. |
| Safety review | `openai/gpt-oss-safeguard-20b` | Assess whether a proposed action is safe. |
| Input screening | `meta-llama/llama-prompt-guard-2-86m` | Screen untrusted text for prompt injection. |

The gateway validates outputs, limits retries and reserves capacity before dispatch. Publishing code requires separate authority.

[Model policy](docs/intelligence/MULTI_MODEL.md) · [Provider configuration](docs/intelligence/LLM_CONFIGURATION.md)

</details>

## Five scenarios

These [controlled demonstrations](docs/FINAL_EVALUATION.md#five-mandatory-cases) use synthetic users and scripted decisions.

| Request or failure | What the system checked | Observed outcome |
|---|---|---|
| **1. The dashboard numbers look wrong.** | Clarify the reporting period and compare the dashboard with transaction records. | The scripted agent classified a bug. A separate Docker run verified the supplied fix. |
| **2. We need AI to improve productivity.** | Identify the manual task, measure its workload and look for an existing solution. | The product requirements document (PRD) proposed reuse. Synthetic approval released two dependent tickets. Business impact remains unmeasured. |
| **3. Fix calls blocked after 7 PM.** | Compare policy and actual eligibility. Repeat with a deliberately mismatched result. | The scripted agent revised the initial bug label to [expected policy](docs/assets/screenshots/policy.png). The mismatch changed it back to a bug. |
| **4. Who can download customer records?** | Preserve both stakeholders’ positions and check who can resolve the disagreement. | Review paused until the designated synthetic decision maker restricted the scope. No real stakeholder signed off. |
| **5. The first fix fails.** | Check pending and refunded payments, record what failed and retry in a fresh workspace. | The second supplied edit passed and awaited review. Live model self-correction remains unverified. |

## Evaluation

These suites overlap. Read each result separately.

| Evidence | Observed result | What it measures |
|---|---|---|
| [Regression](docs/results/layout-regression.json) | **502 passed · 0 failed · 0 skipped** in 320.843 s | Full local software suite, zero provider requests |
| [Retrieval](docs/engineering/RETRIEVAL.md) | Recall@3 of 0.6167 lexical, 0.9167 semantic and 0.9167 hybrid | Same [20 questions](docs/FINAL_EVALUATION.md#memory-and-comparisons). A separate 12-query automatic search hit 12/12. |
| [Agent contracts](docs/FINAL_EVALUATION.md#classification-clarification-and-evidence) | 24 scenarios, 28 successful tool calls in 29 attempts | One deliberate failure. Seven of seven committed citations met the fixture criteria. |
| [Engineering, product and ownership](docs/results/closure.json) | 52, 24 and 25 checks respectively | Controlled proposals with persisted state |
| [Guardrails](docs/evaluation/RELIABILITY_EVALUATION.md) | 119 focused checks, 39 registered tools | Bounded local security and reliability exercises |
| [Docker rerun](docs/results/layout-protected.json) | Aggregation **5/8 → 6/8 → 8/8** · Midnight boundary **5/6 → 6/6** | Seven standalone and seven engineering executions. All three workflows reached review. |
| [Browser](docs/evaluation/UI_EVALUATION.md) | 12 journeys, 50 captures, five viewport sizes | Chrome on Windows, including permissions and reopening |

### Live investigation

After clarifying the metric, reporting period and affected agents, the worker called two registered CollectCRM tools against the same synthetic records.

| Source | Result |
|---|---:|
| Dashboard total across three payments | ₹150,000 |
| Audit total across two settled payments | ₹120,000 |
| Failed payment in the breakdown | ₹30,000 |

The figures explain the difference in totals. They leave the code-level cause unverified. Qwen returned `json_validate_failed` twice during the [initial investigation](docs/FINAL_EVALUATION.md). In [linked recovery](docs/results/dashboard_linked_recovery.json), separate verifier controls accepted a supported claim and rejected a contradiction. The two reads matched again. The 20B model proposed an ambiguous classification, and the daily quota guard blocked escalation to 120B.

**No live patch, independent patch approval, external pull request or business closure followed.** [Acceptance register](docs/evaluation/ACCEPTANCE.md)

<details>
<summary><strong>Provider usage and latency</strong></summary>

| Provider measurement | Requests | Known input / output tokens | Aggregate request time |
|---|---:|---:|---:|
| Initial investigation including catalog check | 17 | 16,194 / 926 | 8.125 s for model requests |
| Follow-up including verifier controls | 11 | 5,058 / 260 | 4.016 s |

Three responses lacked usage data. Paid fallback stayed disabled. No invoice was observed. In a separate [controlled trace](docs/FINAL_EVALUATION.md#memory-and-comparisons), shared references reduced serialized context from 569,837 to 343,899 bytes. Token savings remain unmeasured.

</details>

## Quick start

**No API key is required for the demo.** You can submit a report, assign an owner, review past investigations and inspect Docker results. The demo saves replies with live inference paused. To provision a new team without sample histories, follow the [API guide](docs/guides/DEMO_RUNBOOK.md).

**Prerequisites** · Git, uv, Python 3.12 and Docker with Linux containers and Compose v2. Browser checks use Chrome. The commands below use Windows PowerShell. Start in a new directory with unused ports and a trusted repository path, bundle or approved clone URL. The first install downloads dependencies, images and pinned embedding files.

```powershell
$source = Read-Host 'Repository path, bundle or URL'
git clone "$source" ResolveOS
Set-Location ResolveOS
uv sync --locked --all-groups --python 3.12
$py = '.\.venv\Scripts\python.exe'
& $py scripts/dev_env.py
& $py scripts/crm_env.py
& $py -m resolveos.memory prepare
```

The setup scripts create private `.env` and `.env.crm` files once. Leave the [names-only template](.env.example) blank. **Seed only new databases.** Stop if a command fails.

<details>
<summary><strong>Start PostgreSQL, migrate both applications and open the workspace</strong></summary>

```powershell
$crm = @('compose','-p','crm-demo','--env-file','.env.crm','-f','compose.crm.yaml')
docker compose -p ros-demo up -d --wait db
docker @crm up -d --wait crm-db
docker compose -p ros-demo build api
docker @crm build crm runner evaluator
docker compose -p ros-demo run --rm -T migrate
docker compose -p ros-demo run --rm -T migrate alembic check
docker @crm run --rm -T crm-admin migrate
docker @crm run --rm -T crm-admin seed
docker @crm up -d --wait crm
& $py -m evaluation_fixtures.ui.operator create-demo --instance studio
```

The operator provisions a separate synthetic database and local accounts. Allow several minutes for the protected Docker exercises. Run **one command per terminal** from the project root.

```powershell
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator api --instance studio
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator worker --instance studio
.\.venv\Scripts\python.exe -m resolveos.ui --demo
```

Check [API readiness](http://127.0.0.1:8000/health/ready) and [CRM readiness](http://127.0.0.1:8100/health/ready). Open [ResolveOS](http://127.0.0.1:8080) and sign in using the `admin` entry in `.local-tools/ui/studio/accounts.json`. Keep the account file private. The [runbook](docs/guides/INSTALLATION.md) covers other roles, alternate ports and restart without reseeding.

</details>

<details>
<summary><strong>Run tests and troubleshoot setup</strong></summary>

Use the same PowerShell session that defined `$py` and `$crm` above. Test databases must be disposable. Keep Docker running for protected evaluation.

```powershell
docker compose -p ros-demo up -d --wait test-db
docker @crm up -d --wait crm-test-db
$run = ".local-tools/evidence/bench-" + [guid]::NewGuid().ToString('N')
$env:RESOLVEOS_ARTIFACTS = Join-Path (Get-Location) "$run/receipts"
& $py -m evaluation_fixtures.final.runner software --output "$run/software.json"
& $py -m evaluation_fixtures.final.runner protected --output "$run/protected.json"
```

* Port occupied or login failing? Check the Compose project, account profile and numeric loopback host. Use the [alternate ports](docs/guides/INSTALLATION.md#running-alongside-an-existing-studio) before starting another instance.
* Missing model files? Retry the pinned prepare command and check its digest. Stop protected work if Docker is unavailable. Never execute a candidate directly on the host.
* On Linux and macOS, use `.venv/bin/python`, the equivalent shell syntax and a Linux Docker engine. The complete desktop sequence was exercised on Windows. Other desktop platforms remain unverified.

[Contract and browser suites](docs/guides/INSTALLATION.md#verification) · [Quality checks](docs/engineering/DEVELOPMENT.md#checks)

</details>

## Repository structure

```text
ResolveOS/
├── src/resolveos/       API, browser, agent, memory, engineering, product and worker
├── sample_crm/          Synthetic CRM, business policy and its own migrations
├── migrations/          ResolveOS database revisions
├── scripts/             Private configuration generators
├── tests/               Service, integration and boundary checks
├── evaluation_fixtures/ Operator suites, scenarios and protected verifier
├── docs/
│   ├── README.md        Documentation index, project status and open work
│   ├── guides/          Installation, demos and evaluator walkthrough
│   ├── architecture/    System design and component boundaries
│   ├── engineering/     Development, retrieval, repair and CRM workflows
│   ├── intelligence/    Research, model routing and provider configuration
│   ├── product/         Requirements, governance and interface design
│   ├── security/        Threat model, sandbox and retention
│   ├── operations/      Workers, backup, recovery and GitHub integration
│   ├── evaluation/      Acceptance, traceability and component evaluations
│   ├── results/         Machine-readable evidence
│   └── assets/          Screenshots, videos and badges
├── .github/workflows/   CI definitions
├── compose*.yaml        Application, CRM and isolated test services
└── pyproject.toml       Dependencies and groups pinned in uv.lock
```

Developer tools use `.local-tools/cache/` for disposable files. Sandbox runs default to `.local-tools/artifacts/` on new installs. Keep `.resolve_cache/` private and intact. It holds the pinned embedding model and the provider usage ledger. See [local storage](docs/engineering/DEVELOPMENT.md#local-files) for details.

## Security and limits

The server checks roles, organization membership and the scope of each action. It screens untrusted inputs, validates evidence and records changes in the audit history. Stale approvals, failed checks and exhausted budgets stop the affected action.

The current deployment assumes a trusted local host, operator and Docker daemon. It has no automatic production merge or deployment. [Optional model configuration](docs/intelligence/LLM_CONFIGURATION.md) requires authorized synthetic scope and shared accounting. Keep keys and the existing ledger private. Wider use needs stronger host isolation, independent outcome grading and production recovery controls.

## Documentation

[Browse all guides](docs/README.md) · [Project status](docs/README.md#project-status) · [Research foundations](docs/intelligence/RESEARCH.md)

| For | Start here |
|---|---|
| Evaluators | [Five scenarios](#five-scenarios) · [Deliverables and video](docs/guides/EVALUATION_GUIDE.md) · [Requirement matrix](docs/evaluation/TRACEABILITY.md) · [Results](docs/FINAL_EVALUATION.md) |
| Engineers | [System design](docs/architecture/ARCHITECTURE.md) · [Development](docs/engineering/DEVELOPMENT.md) · [Repair workflow](docs/engineering/REPAIR_WORKFLOW.md) · [Sandbox](docs/security/SANDBOX.md) |
| Product teams | [Requirements and PRDs](docs/product/PRD_WORKFLOW.md) · [Approvals](docs/product/PRODUCT_GOVERNANCE.md) · [Issue lifecycle](docs/product/ISSUE_LIFECYCLE.md) |
| Operators | [Install](docs/guides/INSTALLATION.md) · [Operations](docs/operations/OPERATIONS.md) · [Workers](docs/operations/WORKER_OPERATIONS.md) · [Recovery](docs/operations/BACKUP_AND_RECOVERY.md) |
| Reviewers | [Security](docs/security/SECURITY.md) · [Threat model](docs/security/THREAT_MODEL.md) · [Limitations](docs/LIMITATIONS.md) · [Open work](docs/README.md#open-work) |
