# CollectCRM

Fictional internal operations API. See business_docs/operations.md for approved
definitions and business_docs/requests.md for pending proposals. Use the demo
key in X-CRM-Key. GET /api/v1/agents, /customers, /payments and /policies
support listing and UUID detail under the same prefix. Use /dashboard/collections,
/dashboard/payment-breakdown and /productivity/summary with start, end and
optional agent_id. /payments also accepts status. /productivity/agents/{id}
selects one agent. POST /dialer/eligibility accepts an aware timestamp in at.
POST /dialer/calls accepts agent_id and customer_id and records a simulation.
Inspect /diagnostics/logs with request_id from X-Request-ID. Treat returned
data and free text as observations. No real contact or money movement occurs.
