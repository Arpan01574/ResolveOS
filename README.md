<div align="center">
  <img src="src/resolveos/ui/mark.svg" width="58" alt="">
  <h1>ResolveOS</h1>
  <p><strong>AI-assisted issue investigation for product and engineering teams.</strong><br>
  Investigate unclear requests, test proposed fixes and track decisions through delivery.</p>
  <p>
    <a href="#quick-start"><img src="docs/assets/badges/python.svg" alt="Python 3.12"></a>
    <a href="src/resolveos/main.py"><img src="docs/assets/badges/fastapi.svg" alt="Backend: FastAPI"></a>
    <a href="src/resolveos/ui/__main__.py"><img src="docs/assets/badges/nicegui.svg" alt="Frontend: NiceGUI"></a>
    <a href="src/resolveos/domain/schemas.py"><img src="docs/assets/badges/pydantic.svg" alt="Pydantic validation"></a>
    <a href="docs/architecture/MEMORY_ARCHITECTURE.md"><img src="docs/assets/badges/database.svg" alt="PostgreSQL with pgvector"></a><br>
    <a href="docs/security/SANDBOX.md"><img src="docs/assets/badges/docker.svg" alt="Docker sandbox"></a>
    <a href="docs/architecture/AGENT_ARCHITECTURE.md"><img src="docs/assets/badges/langgraph.svg" alt="LangGraph workflows"></a>
    <a href="docs/engineering/RETRIEVAL.md#local-provider"><img src="docs/assets/badges/minilm.svg" alt="MiniLM embeddings"></a>
    <a href="docs/intelligence/LLM_CONFIGURATION.md#groq-readiness-and-accounting"><img src="docs/assets/badges/groq.svg" alt="Optional inference with the Groq API"></a>
    <a href="docs/results/summary.json"><img src="docs/assets/badges/status.svg" alt="Recorded local regression, 538 passed"></a>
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

### Product walkthrough

**1:05** · Two supplied fixes go through the same Docker checks. The first misses pending and refunded payments. The second passes all eight checks. A separate productivity request shows how an approved requirement becomes engineering tickets.

<video controls playsinline preload="none" width="1088" poster="docs/assets/screenshots/overview.png" src="docs/assets/demo/ResolveOS-demo.mp4">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/screenshots/overview.png">
    <img src="docs/assets/demo/ResolveOS-demo.webp" width="1088" alt="ResolveOS compares two repair attempts, then follows a requirement through review to dependent tickets">
  </picture>
</video>

### Intake and assignment

**0:55** · A customer reports two different collection totals. An administrator assigns the issue and records why. The engineer opens the same conversation with the original figures intact.

<video controls playsinline preload="none" width="1088" poster="docs/assets/screenshots/report.png" src="docs/assets/demo/ResolveOS-intake.mp4">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/screenshots/report.png">
    <img src="docs/assets/demo/ResolveOS-intake.webp" width="1088" alt="A requester enters the report, an administrator assigns it and the engineer reads the saved conversation">
  </picture>
</video>

### Evidence, decisions and follow-up

ResolveOS asks for the missing reporting period, explains a calling restriction and flags conflicting access requirements. Follow the evidence back to its source, see why a passing check still needs requester confirmation, then follow a reminder to the blocked ticket and inspect the worker queue.

<video controls playsinline preload="none" width="1088" poster="docs/assets/screenshots/advanced.png" src="docs/assets/demo/ResolveOS-advanced.mp4">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/screenshots/advanced.png">
    <img src="docs/assets/demo/ResolveOS-advanced.webp" width="1088" alt="A clarification, calling policy decision, stakeholder disagreement, handbook search, delivery check and background job queue in ResolveOS">
  </picture>
</video>

All three recordings use synthetic accounts with model replies paused. The decisions shown were recorded earlier. The third recording saves a new answer and processes two local jobs in an isolated copy.

## Product tour

> **“The collection dashboard is showing incorrect numbers.”**

An operations lead can report this without knowing which query to check. ResolveOS asks which totals to compare and saves the evidence so the next owner can pick up the investigation.

### Sign in and review the dashboard

| [Sign in](docs/assets/screenshots/login.png) | [Team dashboard](docs/assets/screenshots/overview.png) |
|:---:|:---:|
| [![ResolveOS sign-in screen with empty email and password fields](docs/assets/screenshots/login.png)](docs/assets/screenshots/login.png) | [![Administrator overview showing pending reviews and recent issues](docs/assets/screenshots/overview.png)](docs/assets/screenshots/overview.png) |
| A team member signs in to a role-specific workspace. | **Needs attention** separates questions, reviews and decisions from recent activity. |

### From customer to engineer

The [requester describes the problem](docs/assets/screenshots/report.png). An administrator [assigns an owner](docs/assets/screenshots/owner.png) and records a reason. The engineer opens [the same conversation](docs/assets/screenshots/assigned.png) with the original report intact.

The intake demo runs with model replies paused. In a separate recorded investigation, ResolveCore [asks which reporting period to compare](docs/assets/screenshots/clarification.png) and accepts a partial answer. The [timeline](docs/assets/screenshots/timeline.png) preserves the steps for the next reviewer.

### Inspect a proposed repair

The [live investigation](#live-investigation) confirmed a **₹30,000 discrepancy** and handed the issue to engineering. These screens show a separate controlled exercise in which Docker tested two supplied edits against the same defect.

| [Engineering investigation](docs/assets/screenshots/investigation.png) | [Patch and verification](docs/assets/screenshots/verified-diff.png) |
|:---:|:---:|
| [![Engineering view with the investigation summary and both candidate attempts](docs/assets/screenshots/investigation.png)](docs/assets/screenshots/investigation.png) | [![Proposed change with protected test results and review pending](docs/assets/screenshots/verified-diff.png)](docs/assets/screenshots/verified-diff.png) |
| The first edit still counted pending and refunded payments. Reviewers can inspect the [failed checks](docs/assets/screenshots/failed.png). | The second edit passed all eight checks in Docker. A reviewer still has to approve that exact change. |

### Turn a feature request into a decision

| [Product requirements](docs/assets/screenshots/prd.png) | [Stakeholder conflict](docs/assets/screenshots/conflict.png) |
|:---:|:---:|
| [![Product requirements document for reducing manual reporting work](docs/assets/screenshots/prd.png)](docs/assets/screenshots/prd.png) | [![Two stakeholders requesting different customer export permissions](docs/assets/screenshots/conflict.png)](docs/assets/screenshots/conflict.png) |
| “We need AI” becomes a measurable goal to reduce manual reporting. Reviewers can compare [document revisions](docs/assets/screenshots/revisions.png). | One stakeholder requests access to all customers. Another would limit the export to assigned customers. Approval pauses until an authorized reviewer resolves the conflict. |

### Follow the work through approval, delivery and mobile review

| [Ownership and blockers](docs/assets/screenshots/tracking.png) | [Delivery validation](docs/assets/screenshots/delivery.png) | [Mobile review](docs/assets/screenshots/mobile-approval.png) |
|:---:|:---:|:---:|
| [![Assigned work with a dependent ticket waiting for its prerequisite](docs/assets/screenshots/tracking.png)](docs/assets/screenshots/tracking.png) | [![Delivery evidence and acceptance criteria with closure blocked until the requester confirms](docs/assets/screenshots/delivery.png)](docs/assets/screenshots/delivery.png) | <a href="docs/assets/screenshots/mobile-approval.png"><img src="docs/assets/screenshots/mobile-approval.png" width="108" alt="An open approval dialog names the revision and asks the reviewer for a reason"></a> |
| A test ticket waits for its prerequisite. The worker sends [follow-up reminders](docs/assets/screenshots/notifications.png). | The owner records delivery evidence. Closure waits for the requester to confirm the outcome. | Approval applies to the exact revision shown. |

[Approvals inbox](docs/assets/screenshots/approvals.png) · [Mobile overview](docs/assets/screenshots/mobile-overview.png) · [Knowledge and evidence](docs/assets/screenshots/knowledge.png)

## Tech stack

| Where it runs | Technology | Why ResolveOS uses it |
|---|---|---|
| [Frontend](src/resolveos/ui) | NiceGUI, HTTPX | Present role-specific views and send actions through the authenticated API. |
| [Backend](src/resolveos/api) | Python 3.12, FastAPI, Uvicorn, Pydantic | Validate requests and structured decisions before services act on them. |
| [Agent orchestration](src/resolveos/agent) | LangGraph, PostgreSQL checkpoints | Pause for a human answer and resume the same investigation with its earlier context. |
| [Model gateway](src/resolveos/agent/routing.py) | Four Groq models and local or hosted screening | Route simple and complex decisions separately and reserve capacity for safety and verification. |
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
| [CLAM](https://arxiv.org/abs/2212.07769) | [Check before asking](src/resolveos/agent/gates.py#L238-L306) | The [scripted run](docs/evaluation/AGENT_EVALUATION.md#contract-measurements) blocked a repeat question and recovered the answer. |
| [MemGPT](https://arxiv.org/abs/2310.08560) | [Prioritize essential context](src/resolveos/memory/context.py#L111-L154) | [Compaction](docs/evaluation/MEMORY_EVALUATION.md#demonstration-checks) kept all six required entries. Other details remained retrievable. |
| [ReAct](https://arxiv.org/abs/2210.03629) | [Plan from tool results](src/resolveos/agent/planner.py#L239-L261) | Two [live CRM reads](#live-investigation) exposed a ₹30,000 gap. The cause remained unverified. |
| [Reflexion](https://arxiv.org/abs/2303.11366) | [Record a lesson before retrying](src/resolveos/agent/gates.py#L388-L410) | The [controlled retry](docs/evaluation/ENGINEERING_EVALUATION.md#protected-workflows) passed after one reflection. Both edits came from fixtures. |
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

### Which models run, and when?

The [Groq router](src/resolveos/agent/routing.py) selects a model per task. One issue can use several roles. The offline demo makes zero provider calls.

| Role | Configured identifier | Typical job |
|---|---|---|
| Routine decisions | `openai/gpt-oss-20b` | Select a tool, propose a classification or ask a question. |
| Complex reasoning | `openai/gpt-oss-120b` | Plan an investigation, handle escalation or propose an edit. |
| Independent verification | `qwen/qwen3.8-27b` | Compare a claim with its cited evidence and flag contradictions. |
| Safety review | `openai/gpt-oss-safeguard-20b` | Assess whether a proposed action is safe. |
| Input screening | Llama Prompt Guard 2 86M | Screen untrusted text [locally on CPU or through Groq](docs/intelligence/LLM_CONFIGURATION.md#local-prompt-guard). |

The gateway validates outputs, limits retries and reserves capacity before dispatch. Publishing code requires separate authority.

[Model policy](docs/intelligence/MULTI_MODEL.md) · [Provider configuration](docs/intelligence/LLM_CONFIGURATION.md)

## Five scenarios

These [controlled demonstrations](docs/product/REQUIREMENTS.md) use synthetic users and scripted decisions.

| Request or failure | What the system checked | Observed outcome |
|---|---|---|
| **1. The dashboard numbers look wrong.** | Clarify the reporting period and compare the dashboard with transaction records. | The scripted agent classified a bug. A separate Docker run verified the supplied fix. |
| **2. We need AI to improve productivity.** | Identify the manual task, measure its workload and look for an existing solution. | The product requirements document (PRD) proposed reuse. Synthetic approval released two dependent tickets. Business impact remains unmeasured. |
| **3. Fix calls blocked after 7 PM.** | Compare policy and actual eligibility. Repeat with a deliberately mismatched result. | The scripted agent revised the initial bug label to [expected policy](docs/assets/screenshots/policy.png). The mismatch changed it back to a bug. |
| **4. Who can download customer records?** | Preserve both stakeholders’ positions and check who can resolve the disagreement. | Review paused until the designated synthetic decision maker restricted the scope. No real stakeholder signed off. |
| **5. The first fix fails.** | Check pending and refunded payments, record what failed and retry in a fresh workspace. | The second supplied edit passed and awaited review. Live model self-correction remains unverified. |

## Evaluation

The [recorded results](docs/FINAL_EVALUATION.md) separate local software tests, controlled scenarios and live inference. The suites overlap.

| What ran | Observed result | Scope |
|---|---|---|
| [Local regression](docs/results/summary.json) | **538 passed · 0 failed · 0 skipped** | 324.57 seconds with inference disabled |
| [Workflow tests](docs/FINAL_EVALUATION.md#product-and-ownership) | **7/7 passed** | Real services and scripted decisions across six tests |
| [Docker verification](docs/FINAL_EVALUATION.md#engineering-and-recovery) | Aggregation **5/8 → 6/8 → 8/8** · Date boundary **5/6 → 6/6** | Defective baselines, supplied edits and regression controls |
| [Retrieval](docs/FINAL_EVALUATION.md#memory-and-comparisons) | Recall@3 **0.62 → 0.92** | Lexical versus hybrid search across 20 synthetic questions |
| [Decision contracts](docs/evaluation/AGENT_EVALUATION.md) | 24 scenarios · 28 successful tool calls in 29 attempts | One deliberate failure tested recovery |


### Live investigation

After clarifying the metric, reporting period and affected agents, the worker called two registered CollectCRM tools against the same synthetic records.

| Source | Result |
|---|---:|
| Dashboard total across three payments | ₹150,000 |
| Audit total across two settled payments | ₹120,000 |
| Failed payment in the breakdown | ₹30,000 |

ResolveOS [classified the discrepancy as a bug](docs/FINAL_EVALUATION.md#accepted-dashboard-decision). Qwen independently checked the evidence and the handoff to engineering. The model traced the report into the collection aggregator and related functions. A request exceeded the configured size limit before the model proposed a fix. **The live issue remains open.**


## Quick start

**No API key is required for the demo.** You can submit a report, assign an owner, review past investigations and inspect Docker results. The demo saves replies with live inference paused. To provision a new team without sample histories, follow the [API guide](docs/guides/DEMO_RUNBOOK.md).

**Already set up Studio?** Start Docker Desktop, open [app.py](app.py) in VS Code and click **Run Python File**. You can also run `python app.py` from the project root. The launcher selects the project environment and opens the dashboard in Chrome as the local synthetic administrator. Close the Studio window to stop the temporary API and UI.

**Switch roles** with `python app.py --role requester`, `--role engineer` or `--role stakeholder`. Use `python app.py --login` for manual sign-in. The [browser guide](docs/guides/BROWSER_GUIDE.md) covers all six local accounts, account boundaries and each step of the handoff.

For the [guided tour](docs/guides/INSTALLATION.md#present-the-existing-studio), run `python app.py --tour` or double-click [Show-ResolveOS.cmd](scripts/Show-ResolveOS.cmd). Compare the two engineering attempts, inspect the requirement revisions and follow the ticket dependency.

**Prerequisites** · Git, uv, Python 3.12 and Docker with Linux containers and Compose v2. Browser checks use Chrome. The commands below use Windows PowerShell. Start in a new directory with unused ports and a trusted repository path, bundle or approved clone URL. The first install downloads dependencies, images and pinned embedding files.

<details>
<summary><strong>Show quick start commands</strong></summary>

```powershell
$source = Read-Host 'Repository path, bundle or URL'
git clone "$source" ResolveOS
Set-Location ResolveOS
uv sync --locked --group semantic --group ui --group browser --python 3.12
$py = '.\.venv\Scripts\python.exe'
& $py scripts/dev_env.py
& $py scripts/crm_env.py
& $py -m resolveos.memory prepare
```

</details>

The setup scripts create private `.env` and `.env.crm` files once. Leave the [names-only template](.env.example) blank. **Seed only new databases.** Stop if a command fails.

### Start PostgreSQL, migrate both applications and open the workspace

<details>
<summary><strong>Show database, migration and startup commands</strong></summary>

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

The operator provisions a separate synthetic database and local accounts. Allow several minutes for the protected Docker exercises. Once setup finishes, run `python app.py` to open Studio. To include the background worker and use the fixed ports below, run **one command per terminal** from the project root.

```powershell
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator api --instance studio
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator worker --instance studio
.\.venv\Scripts\python.exe -m resolveos.ui --demo
```

</details>

For the three-terminal setup, check [API readiness](http://127.0.0.1:8000/health/ready) and [CRM readiness](http://127.0.0.1:8100/health/ready). Open [ResolveOS](http://127.0.0.1:8080) and sign in using the `admin` entry in `.local-tools/ui/studio/accounts.json`. Keep the account file private. The [runbook](docs/guides/INSTALLATION.md) covers other roles, alternate ports and restart without reseeding.

### Run tests and troubleshoot setup

<details>
<summary><strong>Show test commands and troubleshooting tips</strong></summary>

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

</details>

[Contract and browser suites](docs/guides/INSTALLATION.md#verification) · [Quality checks](docs/engineering/DEVELOPMENT.md#checks)

## Repository structure

```text
ResolveOS/
├── app.py               Local dashboard, role selector, guided tour and videos
├── src/resolveos/       API, browser, agent, memory, engineering, product and worker
├── sample_crm/          Synthetic CRM, business policy and its own migrations
├── migrations/          ResolveOS database revisions
├── scripts/             Local configuration generators and guided tour launcher
├── tests/               Service, integration and boundary checks
├── evaluation_fixtures/ Operator suites, scenarios and protected verifier
├── docs/
│   ├── README.md        Documentation index, project status and open work
│   ├── FINAL_EVALUATION.md  Recorded results
│   ├── guides/          Installation, demos and evaluator walkthrough
│   ├── architecture/    System design and component boundaries
│   ├── engineering/     Development, retrieval, repair and CRM workflows
│   ├── intelligence/    Research, model routing and provider configuration
│   ├── product/         Requirements, governance and interface design
│   ├── security/        Threat model, sandbox and retention
│   ├── operations/      Workers, backup, recovery and GitHub integration
│   ├── evaluation/      Test coverage and verification methods
│   ├── results/         Aggregate measurements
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
| Evaluators | [Five scenarios](#five-scenarios) · [Demo chapters](docs/guides/EVALUATION_GUIDE.md) · [Test map](docs/evaluation/TRACEABILITY.md) · [Results](docs/FINAL_EVALUATION.md) |
| Engineers | [System design](docs/architecture/ARCHITECTURE.md) · [Development](docs/engineering/DEVELOPMENT.md) · [Repair workflow](docs/engineering/REPAIR_WORKFLOW.md) · [Sandbox](docs/security/SANDBOX.md) |
| Product teams | [Requirements and PRDs](docs/product/PRD_WORKFLOW.md) · [Approvals](docs/product/PRODUCT_GOVERNANCE.md) · [Issue lifecycle](docs/product/ISSUE_LIFECYCLE.md) |
| Operators | [Install](docs/guides/INSTALLATION.md) · [Operations](docs/operations/OPERATIONS.md) · [Workers](docs/operations/WORKER_OPERATIONS.md) · [Recovery](docs/operations/BACKUP_AND_RECOVERY.md) |
| Reviewers | [Security](docs/security/SECURITY.md) · [Threat model](docs/security/THREAT_MODEL.md) · [Limitations](docs/LIMITATIONS.md) · [Open work](docs/README.md#open-work) |
