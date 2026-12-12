# CollectCRM operating handbook

Version 1, approved by the Demo Operations Council, effective 2025-01-01 UTC.
Fictional demonstration policy only. All times refer to Asia/Kolkata.

## Collections and reports

A collection is a SETTLED payment. FAILED means the attempt was unsuccessful.
PENDING awaits confirmation. REFUNDED represents a formerly settled payment
fully reversed in place. Exclude all three from successful counts and amounts.
Store positive integer paise in INR. Divide by 100 only for display.

Interpret start and end as local calendar dates from midnight inclusive to
midnight exclusive, converted to UTC before filtering. A one-day report uses
the following day as end. Apply the optional agent filter before aggregating.
Dashboard totals must match settled payment details for identical filters.
The payment breakdown groups all statuses for reconciliation. Lists paginate
by limit (1–100) and offset. The default reporting period is January and
February 2026. Reports are available as JSON to authorized internal demo users.
Downloadable exports and automatic summaries are unavailable.

## OUTBOUND v1

Use the latest approved, effective policy from the policy register. Calls
can start at 09:00 inclusive through 19:00 exclusive in Asia/Kolkata.
Keep both denied and completed attempts. Eligibility is a preview. Only the
server clock governs new simulated calls. No external calls occur.

## Productivity

Agents review assignments, search accounts, call customers and record notes
and payment data. Managers prepare reports. Count each recorded attempt,
including blocked requests, and count CONNECTED as a successful outcome.
Divide total connected seconds by connected calls (zero for an empty set).
Sum recorded seconds separately for calls, summaries, searches, manual entry
and report preparation. Total activity is their sum, without adding dialer
durations again. These are recorded efforts, not unique wall time. Count
successful collections using settled payments. Filter each stream by its
own start timestamp and responsible agent. Investigate manual work with
interviews and timing data before deciding which workflow to change.
