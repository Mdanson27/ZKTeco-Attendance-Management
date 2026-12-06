-- One-time additive migration; run as schema owner in a transaction.
BEGIN;
CREATE TABLE IF NOT EXISTS attendance.compliance_incidents (
 organization_id uuid NOT NULL, assignment_id uuid NOT NULL, employee_id uuid NOT NULL,
 work_date date NOT NULL, kind text NOT NULL CHECK(kind IN ('late','absence')),
 evidence text NOT NULL, status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','excused','unexcused','withdrawn')),
 reason text, reviewed_by text, reviewed_at timestamptz,
 PRIMARY KEY(organization_id,assignment_id,kind),
 FOREIGN KEY(organization_id,employee_id) REFERENCES attendance.employees(organization_id,id)
);
CREATE TABLE IF NOT EXISTS attendance.compliance_hods (
 organization_id uuid NOT NULL, department_id uuid NOT NULL, email text NOT NULL,
 PRIMARY KEY(organization_id,department_id,email),
 FOREIGN KEY(organization_id,department_id) REFERENCES attendance.departments(organization_id,id)
);
CREATE TABLE IF NOT EXISTS attendance.compliance_contacts (
 organization_id uuid NOT NULL, employee_id uuid NOT NULL, email text NOT NULL,
 PRIMARY KEY(organization_id,employee_id),
 FOREIGN KEY(organization_id,employee_id) REFERENCES attendance.employees(organization_id,id)
);
CREATE TABLE IF NOT EXISTS attendance.compliance_warnings (
 organization_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(),
 employee_id uuid NOT NULL, kind text NOT NULL CHECK(kind IN ('late','absence')),
 recipient text NOT NULL, subject text NOT NULL, body text NOT NULL,
 status text NOT NULL DEFAULT 'approved' CHECK(status IN ('approved','sending','sent','uncertain','cancelled')),
 approved_by text NOT NULL, approved_at timestamptz NOT NULL DEFAULT now(), sent_at timestamptz,
 PRIMARY KEY(organization_id,id),
 FOREIGN KEY(organization_id,employee_id) REFERENCES attendance.employees(organization_id,id)
);
CREATE TABLE IF NOT EXISTS attendance.compliance_warning_items (
 organization_id uuid NOT NULL, assignment_id uuid NOT NULL, kind text NOT NULL, warning_id uuid NOT NULL,
 PRIMARY KEY(organization_id,assignment_id,kind),
 FOREIGN KEY(organization_id,assignment_id,kind) REFERENCES attendance.compliance_incidents(organization_id,assignment_id,kind),
 FOREIGN KEY(organization_id,warning_id) REFERENCES attendance.compliance_warnings(organization_id,id)
);
ALTER TABLE attendance.compliance_incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE attendance.compliance_incidents FORCE ROW LEVEL SECURITY;
CREATE POLICY compliance_org ON attendance.compliance_incidents USING (organization_id::text = current_setting('app.organization_id',true)) WITH CHECK (organization_id::text = current_setting('app.organization_id',true));
GRANT SELECT, INSERT, UPDATE ON attendance.compliance_incidents TO attendance_runtime;
ALTER TABLE attendance.compliance_hods ENABLE ROW LEVEL SECURITY;
ALTER TABLE attendance.compliance_hods FORCE ROW LEVEL SECURITY;
CREATE POLICY compliance_org ON attendance.compliance_hods USING (organization_id::text = current_setting('app.organization_id',true)) WITH CHECK (organization_id::text = current_setting('app.organization_id',true));
GRANT SELECT, INSERT, UPDATE, DELETE ON attendance.compliance_hods TO attendance_runtime;
ALTER TABLE attendance.compliance_contacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE attendance.compliance_contacts FORCE ROW LEVEL SECURITY;
CREATE POLICY compliance_org ON attendance.compliance_contacts USING (organization_id::text = current_setting('app.organization_id',true)) WITH CHECK (organization_id::text = current_setting('app.organization_id',true));
GRANT SELECT, INSERT, UPDATE ON attendance.compliance_contacts TO attendance_runtime;
ALTER TABLE attendance.compliance_warnings ENABLE ROW LEVEL SECURITY;
ALTER TABLE attendance.compliance_warnings FORCE ROW LEVEL SECURITY;
CREATE POLICY compliance_org ON attendance.compliance_warnings USING (organization_id::text = current_setting('app.organization_id',true)) WITH CHECK (organization_id::text = current_setting('app.organization_id',true));
GRANT SELECT, INSERT, UPDATE ON attendance.compliance_warnings TO attendance_runtime;
ALTER TABLE attendance.compliance_warning_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE attendance.compliance_warning_items FORCE ROW LEVEL SECURITY;
CREATE POLICY compliance_org ON attendance.compliance_warning_items USING (organization_id::text = current_setting('app.organization_id',true)) WITH CHECK (organization_id::text = current_setting('app.organization_id',true));
GRANT SELECT, INSERT, UPDATE ON attendance.compliance_warning_items TO attendance_runtime;
COMMIT;
