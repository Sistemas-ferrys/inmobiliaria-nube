CREATE TABLE IF NOT EXISTS hr_version (version TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS hr_users (id TEXT PRIMARY KEY, company INTEGER NOT NULL, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, manager TEXT, enabled INTEGER NOT NULL DEFAULT 1, odoo_id INTEGER, epoch TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS hr_sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, epoch TEXT NOT NULL, expires TEXT NOT NULL, csrf TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hr_policy (company INTEGER PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hr_events (id TEXT PRIMARY KEY, company INTEGER NOT NULL, employee TEXT NOT NULL, actor TEXT NOT NULL, kind TEXT NOT NULL, timestamp TEXT NOT NULL, timezone TEXT NOT NULL, version INTEGER NOT NULL, key TEXT NOT NULL, UNIQUE(employee,key));
CREATE TABLE IF NOT EXISTS hr_requests (id TEXT PRIMARY KEY, company INTEGER NOT NULL, employee TEXT NOT NULL, kind TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL, units REAL NOT NULL, detail TEXT NOT NULL, state TEXT NOT NULL, version INTEGER NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL, key TEXT NOT NULL, UNIQUE(employee,key));
CREATE TABLE IF NOT EXISTS hr_schedules (id TEXT PRIMARY KEY, company INTEGER NOT NULL, employee TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL, state TEXT NOT NULL, version INTEGER NOT NULL, reason TEXT NOT NULL, key TEXT NOT NULL, UNIQUE(employee,key));
CREATE TABLE IF NOT EXISTS hr_decisions (id TEXT PRIMARY KEY, company INTEGER NOT NULL, request_id TEXT NOT NULL, actor TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL, UNIQUE(request_id));
CREATE TABLE IF NOT EXISTS hr_outbox (id TEXT PRIMARY KEY, company INTEGER NOT NULL, employee TEXT NOT NULL, target TEXT NOT NULL, source_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, remote_id TEXT, error TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS hr_audit (id TEXT PRIMARY KEY, company INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, object_id TEXT NOT NULL, created TEXT NOT NULL, prev_hash TEXT NOT NULL, digest TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hr_periods (company INTEGER NOT NULL, period TEXT NOT NULL, actor TEXT NOT NULL, closed TEXT NOT NULL, PRIMARY KEY(company,period));
CREATE TABLE IF NOT EXISTS hr_limits (key TEXT PRIMARY KEY, count INTEGER NOT NULL, until_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS hr_events_scope ON hr_events(company,employee,timestamp,id);
CREATE INDEX IF NOT EXISTS hr_requests_scope ON hr_requests(company,state,employee);
CREATE INDEX IF NOT EXISTS hr_audit_scope ON hr_audit(company,created,id);
INSERT INTO hr_version(version) VALUES('1-jornada') ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS hr_intervals (id TEXT PRIMARY KEY, company INTEGER NOT NULL, employee TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT, version INTEGER NOT NULL, source TEXT NOT NULL, remote_id INTEGER, remote_write_date TEXT, sync_state TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hr_interval_history (id TEXT PRIMARY KEY, company INTEGER NOT NULL, employee TEXT NOT NULL, interval_id TEXT NOT NULL, version INTEGER NOT NULL, actor TEXT NOT NULL, old_data TEXT NOT NULL, new_data TEXT NOT NULL, created TEXT NOT NULL, key TEXT NOT NULL, UNIQUE(employee,key));
CREATE TABLE IF NOT EXISTS hr_odoo_profiles (employee TEXT PRIMARY KEY, company INTEGER NOT NULL, odoo_id INTEGER NOT NULL, data TEXT NOT NULL, checked TEXT NOT NULL, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hr_leave_mirrors (id TEXT PRIMARY KEY, company INTEGER NOT NULL, employee TEXT NOT NULL, type_id INTEGER NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL, unit TEXT NOT NULL, period TEXT NOT NULL, state TEXT NOT NULL, remote_id INTEGER, remote_write_date TEXT, created TEXT NOT NULL, key TEXT NOT NULL, UNIQUE(employee,key));
INSERT INTO hr_version(version) VALUES('2-odoo-central') ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS hr_correction_requests (id TEXT PRIMARY KEY,company INTEGER NOT NULL,employee TEXT NOT NULL,interval_id TEXT,base_version INTEGER,start_at TEXT NOT NULL,end_at TEXT,reason TEXT NOT NULL,state TEXT NOT NULL,requested_by TEXT NOT NULL,created TEXT NOT NULL,decided_by TEXT,decided_at TEXT,decision_note TEXT NOT NULL DEFAULT '',key TEXT NOT NULL,UNIQUE(employee,key));
CREATE TABLE IF NOT EXISTS hr_weekly_reviews (id TEXT PRIMARY KEY,company INTEGER NOT NULL,employee TEXT NOT NULL,start_date TEXT NOT NULL,end_date TEXT NOT NULL,expected_seconds REAL,worked_seconds REAL NOT NULL,difference_seconds REAL,state TEXT NOT NULL,calculation TEXT NOT NULL,updated TEXT NOT NULL,UNIQUE(company,employee,start_date));
CREATE TABLE IF NOT EXISTS hr_management_history (id TEXT PRIMARY KEY,company INTEGER NOT NULL,employee TEXT NOT NULL,actor TEXT NOT NULL,kind TEXT NOT NULL,object_id TEXT NOT NULL,data TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hr_schedule_overrides (employee TEXT PRIMARY KEY,company INTEGER NOT NULL,data TEXT NOT NULL,version INTEGER NOT NULL,updated TEXT NOT NULL);
INSERT INTO hr_version(version) VALUES('3-calendar-reviews') ON CONFLICT DO NOTHING;

-- Additive, idempotent. No identities, credentials or histories are replaced.
CREATE TABLE IF NOT EXISTS hr_session_audiences(token TEXT PRIMARY KEY,user_id TEXT NOT NULL,audience TEXT NOT NULL,created TEXT NOT NULL);
INSERT INTO hr_version(version) VALUES('8-personal-cloud') ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS security_mfa_factors(user_id TEXT NOT NULL,audience TEXT NOT NULL,secret_enc TEXT NOT NULL,enabled INTEGER NOT NULL,last_counter BIGINT NOT NULL,version TEXT NOT NULL,PRIMARY KEY(user_id,audience));
CREATE TABLE IF NOT EXISTS security_mfa_challenges(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,audience TEXT NOT NULL,binding TEXT NOT NULL,factor_version TEXT NOT NULL,expires BIGINT NOT NULL,used INTEGER NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS security_mfa_recovery(user_id TEXT NOT NULL,audience TEXT NOT NULL,digest TEXT NOT NULL,used INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(user_id,audience,digest));
CREATE TABLE IF NOT EXISTS security_mfa_limits(user_id TEXT NOT NULL,audience TEXT NOT NULL,count INTEGER NOT NULL,until_at BIGINT NOT NULL,PRIMARY KEY(user_id,audience));
CREATE TABLE IF NOT EXISTS security_mfa_sessions(token TEXT PRIMARY KEY,user_id TEXT NOT NULL,audience TEXT NOT NULL,version TEXT NOT NULL);

INSERT INTO hr_version(version) VALUES('9-production-security') ON CONFLICT DO NOTHING;
