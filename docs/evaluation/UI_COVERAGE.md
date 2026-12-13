# Browser access and API coverage

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

The UI reads organization, issue and run views through the authenticated API. Every operation rechecks current membership. Staff means engineers and administrators. Reporters can read their own issues. Stakeholders and staff have team visibility subject to disclosure rules.

The [six Studio accounts](../guides/BROWSER_GUIDE.md#sign-in-as-the-right-person) exercise four roles. Two requesters allow a same-organization privacy check. The second administrator belongs to a different organization. Assignment and reviewer appointment are record-specific.

In this table, `O` stands for `/api/v1/organizations/{organization_id}`, `I` for `O/issues/{issue_id}` and `R` for `I/agent/runs/{run_id}`.

| Surface | Read and request | Response | Authority | Loading, empty or failure state | Related action |
|---|---|---|---|---|---|
|Login, account|GET /api/v1/auth/me|Profile with memberships|authenticated|signing in / no membership / reauthenticate|POST /api/v1/auth/login Login → Token|
|Overview, issues|GET O/workspace, GET O/workspace/issues, GET I|Visible counts, issues and detail|Member visibility|Loading, create first issue, retry|POST O/issues|
|Conversation|GET I/messages limit offset|MessageView list|member visibility|loading / invite reply / retain draft|POST I/messages Reply → MessageView|
|Journal|GET I/events limit offset|EventView list|staff|loading / no activity / restrict|append via messages only|
|Assistant|GET I/agent/runs, R, R/events after|latest actor run, state and progress list|actor|poll / no runs / stale|POST I/agent/runs, I/product/runs or I/agent/runs/engineering Objective, R/cancel or R/resume subject to capability|
|Review inbox|GET R, R/engineering or I/product view=approvals|question, binding, run and interrupt|actor, staff for patch, disclosed appointed reviewer for PRD|loading / clear / reject stale|POST R/interrupts/{interrupt_id}/respond Answer → state|
|Engineering|GET R/engineering and /attempts/{attempt_id} below it|findings, attempts, receipts, diff, preview|staff details only|loading / no investigation / restrict|bound patch decision|
|PRD|GET I/product view=status, document, compare, history, source, trace, conflicts, plans, tickets, progress with number/base/source|revision, delta, positions, proposal, work|staff, disclosed subset to appointed stakeholder, progress for member|loading / discovery / disclosure required|POST I/product/authority Assignment, /disclose Target, /resolve Resolve and /tickets Release|
|Ownership|GET I/flow view=progress, validation, tickets, blockers, history, followups|milestones, validation binding, ordered work, dependencies, reminders|member progress, reporter feedback, staff details, admin followups|loading / unenrolled / state changed|POST I/flow discriminated Command including TicketAction, Manual, Feedback and Transition|
|Notifications|GET O/notifications limit offset|unread count and items|recipient with current visibility|loading / caught up / retry|POST O/notifications/{notice_id}/read → read|
|Knowledge|POST I/knowledge|Scoped results|Search and issue permissions|Searching, refine or unavailable|Read-only search|
|Operations|GET /health/live, /health/ready and O/operations|status, counts, pulses and integration snapshot|admin|loading / unknown / degraded|read only. No time series|
|ResolveBench|reviewed offline summaries|aggregate measurements|authenticated|local / outstanding / unavailable|no live scoring or evaluator access|

## Decision bindings

The [API contracts](../architecture/UI_ARCHITECTURE.md#backend-additions) cover issue discovery, scoped retrieval, interrupt answers and staff validation details. Recording a response can use `resume=false`. A decision in the queue still requires a current binding and fresh authority at submission.

See the [browser journeys](UI_EVALUATION.md) and [interface guide](../guides/FRONTEND_GUIDE.md).
