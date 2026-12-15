# GAZ HR integration — proposed v1 contract

This is the AutoMinds-side proposal, not a verified GAZ vendor API. It is disabled by default. Do not enable in production before GAZ approves the schema, processing purpose, service credentials, access scope, and retention rules.

## Identity

GAZ uses the exact original HR Staff ID, as a string (e.g. "001"). AutoMinds displays AA-001 internally. Never substitute a scanner PIN, spreadsheet row number, integer, or internal database UUID. Unknown and ambiguous identities return 404 and 409 respectively.

## Machine endpoints

Use the HTTPS backend origin, not the browser workspace proxy. Send Authorization: Bearer <scope-specific secret>. Keep secrets in a service secret store and never in a browser, URL, log or source repository.

| Method | Path | Scope |
| --- | --- | --- |
| GET | /api/gaz-integration/v1/employees/{staff_id} | Read |
| GET | /api/gaz-integration/v1/attendance?start=YYYY-MM-DD&end=YYYY-MM-DD | Read |
| POST | /api/gaz-integration/v1/changes | Write |

Optional attendance filter: hr_staff_id (exact raw ID). At most seven local calendar dates per request; use smaller periods if the underlying report limit is reached. Responses contain stable event IDs, raw HR staff IDs, offset-aware observation times, work date, event type and actual scanner station. Only linked, policy-derived clock-in/out observations are returned, not certified hours, absence determinations or payroll. Consumers should upsert by event ID and reconcile classifications that change on re-export; a record missing from a later export must not automatically trigger a payroll deduction. No biometric templates, personal emails, phone numbers or raw device PINs are included.

## Incoming events

Synthetic example:

    {"event_id":"leave-001","hr_staff_id":"001","kind":"leave","status":"approved","effective_date":"2026-12-15","end_date":"2026-12-16"}

Leave accepts approved or cancelled with a valid inclusive date range. Employment accepts active or inactive with one effective date and no end date. The caller must use a distinct event ID for each change, including cancellations. Exact replay returns duplicate=true; reuse of an event ID with different content returns 409.

Incoming events are staged in the existing audit store for HR review; they do not change employee employment status, alter attendance, excuse absences, or dispatch warnings. No automatic application or outbound polling is included. The owner/HR workspace shows the latest 100 received events in Audit & settings.

## Activation checklist

- Agree actual vendor URL, authentication, data fields, time zone, status vocabulary, event IDs, cancellation and correction semantics, pagination and reconciliation requirements.
- Provision a dedicated authorized service membership, separate from a human account; the server enforces organization-wide HR access.
- Configure GAZ_HR_INTEGRATION_ENABLED=true only when approved, GAZ_HR_INTEGRATION_SUBJECT (dedicated service member UUID), GAZ_HR_INTEGRATION_READ_TOKEN and GAZ_HR_INTEGRATION_WRITE_TOKEN (distinct high-entropy secrets, each at least 32 characters).
- Keep service routes behind HTTPS; restrict network access/rate limits at the gateway, configure secret rotation and audit review. The browser proxy exposes only the authenticated HR status view.
- Test synthetic IDs including leading zeros, missing/duplicate IDs, scope denial, exact replay, overnight observations and date boundaries. Verify a controlled end-to-end exchange before any real data transmission.
- Agree how approved leave/employment events are reviewed/applied and how corrections/retractions are synchronized. This requires a separate implementation after GAZ confirms the contract.

The status page indicates local configuration readiness, not actual vendor connectivity. No real data has been exchanged as part of implementing this contract.
