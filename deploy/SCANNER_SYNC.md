# Two-source attendance pilot

Run the collector on an authorized VPN-connected host, not on shared HR hosting.
The sources are an existing BioTime REST service and an F18 TCP SDK endpoint.
Install the backend requirements and the approved pyzk package in a dedicated virtual environment.
No credentials, customer records, device serials or private addresses belong in Git.

Set BIOTIME_HOST, BIOTIME_SERIAL, F18_HOST and F18_SERIAL locally.
Run `python -m backend.scanner_sync --source both --since YYYY-MM-DD --once`.
Enter authorized read-only BioTime credentials and the approved F18 communication key locally.
The default is dry-run. It prints counts only, not employee names or punch details.
Run one source independently with --source biotime or --source f18.

Before enabling uploads:
- Reconcile the cloud device registry with the actual physical locations and serials.
- Verify both clocks and timezone; preserve original times, never silently correct.
- Agree the historical cutoff and cloud data handling with HR.
- Review raw punch/verification mappings (especially unknown F18 punch 255).
- Create scoped device-specific credentials in the private receiver registry.
- Verify receiver live gate, database isolation, replay deduplication and dashboard authorization.
- Keep employee identity unresolved until official HR staff IDs are mapped.
- Keep notifications and payroll/disciplinary processing disabled until coverage and mappings are verified.

The existing authenticated HTTPS receiver accepts batches with X-Device-Token and returns
an acknowledgement after commit. Set ATTENDANCE_INGEST_URL, BIOTIME_INGEST_TOKEN and
F18_INGEST_TOKEN through secure runtime configuration, then explicitly add --send.
Never expose BioTime or port 4370 publicly. Do not change scanner settings.
The receiver deduplicates exact per-device punch tuples, which can collapse genuinely
identical same-second events. Source IDs/upload timestamps are not yet persisted.
Production needs durable checkpoints, source provenance, bounded incremental reads,
clock validation, service supervision and approved data retention. Repeated F18 full
history reads may be expensive; measure before enabling continuous polling.
