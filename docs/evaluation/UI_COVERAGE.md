# Browser interface coverage

The starting point is FastAPI OpenAPI at 0ca24a1 and the underlying projections for generic Payload responses. O means /api/v1/organizations/{organization_id}, I means O/issues/{issue_id}, R means I/agent/runs/{run_id}. A member can read their own reports. Stakeholders and staff can read team reports. Staff means engineers and admins. Every operation checks current membership.

|Surface|Read and request|Response|Authority|Loading / empty / failure|Related write and initial gap|
|---|---|---|---|---|---|
|Login, account|GET /api/v1/auth/me|Profile with memberships|authenticated|signing in / no membership / reauthenticate|POST /api/v1/auth/login Login → Token. Needs org name|
|Overview, issues|GET O/issues limit offset, GET I|IssueView list or item|member visibility|skeleton / create first / retry|POST O/issues Report → IssueView. Needs counts, search and safe run discovery|
|Conversation|GET I/messages limit offset|MessageView list|member visibility|loading / invite reply / retain draft|POST I/messages Reply → MessageView|
|Journal|GET I/events limit offset|EventView list|staff|loading / no activity / restrict|append via messages only|
|Assistant|GET I/agent/runs, R, R/events after|latest actor run, state and progress list|actor|poll / no runs / stale|POST I/agent/runs, I/product/runs or I/agent/runs/engineering Objective, R/cancel or R/resume subject to capability. Need to separate recording answers from metered continuation|
|Review inbox|GET R, R/engineering or I/product view=approvals|question, binding, run and interrupt|actor, staff for patch, disclosed appointed reviewer for PRD|loading / clear / reject stale|POST R/interrupts/{interrupt_id}/respond Answer → state. No cross-issue queue|
|Engineering|GET R/engineering and /attempts/{attempt_id} below it|findings, attempts, receipts, diff, preview|staff details only|loading / no investigation / restrict|bound patch decision. No publication route|
|PRD|GET I/product view=status, document, compare, history, source, trace, conflicts, plans, tickets, progress with number/base/source|revision, delta, positions, proposal, work|staff, disclosed subset to appointed stakeholder, progress for member|loading / discovery / disclosure required|POST I/product/authority Assignment, /disclose Target, /resolve Resolve and /tickets Release. Requires member choices|
|Ownership|GET I/flow view=progress, validation, tickets, blockers, history, followups|milestones, validation binding, ordered work, dependencies, reminders|member progress, reporter feedback, staff details, admin followups|loading / unenrolled / state changed|POST I/flow discriminated Command including TicketAction, Manual, Feedback and Transition|
|Notifications|GET O/notifications limit offset|unread count and items|recipient with current visibility|loading / caught up / retry|POST O/notifications/{notice_id}/read → read|
|Knowledge|existing MemoryManager search with Query|Results with scoped hits|existing search policy|searching / refine / retrieval unavailable|read only. Needs authenticated route|
|Operations|GET /health/live, /health/ready and O/operations|status, counts, pulses and integration snapshot|admin|loading / unknown / degraded|read only. No time series|
|ResolveBench|reviewed offline summaries|aggregate measurements|authenticated|local / outstanding / unavailable|no live scoring or evaluator access|

## Result of the audit

The [implemented extensions](../architecture/UI_ARCHITECTURE.md#backend-additions) cover directory and issue discovery through `GET O/workspace` and `GET O/workspace/issues`, scoped retrieval through `POST I/knowledge`, interrupt answers with `resume=false` and staff validation details. The browser follows existing service checks for disclosure, membership and writes. A queue entry is a link to a decision that is checked again on submission. No credential, model launch, publication or database administration endpoint was added.
