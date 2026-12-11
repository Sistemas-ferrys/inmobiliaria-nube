-- Additive. Apply with cloud.db_bootstrap to include grants.

CREATE TABLE IF NOT EXISTS v3_companies(id INTEGER PRIMARY KEY,name TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'unverified');
CREATE TABLE IF NOT EXISTS v3_modules(company INTEGER NOT NULL,module TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 0,actor TEXT NOT NULL,updated TEXT NOT NULL,PRIMARY KEY(company,module));
CREATE TABLE IF NOT EXISTS v3_accounts(id TEXT PRIMARY KEY,company INTEGER NOT NULL,channel TEXT NOT NULL,data TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 0,state TEXT NOT NULL DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS v3_secrets_requests(id TEXT PRIMARY KEY,company INTEGER NOT NULL,name TEXT NOT NULL,ciphertext TEXT NOT NULL,state TEXT NOT NULL,error TEXT NOT NULL,actor TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v3_public_keys(id TEXT PRIMARY KEY,pem TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v3_cases(id TEXT PRIMARY KEY,company INTEGER NOT NULL,thread TEXT NOT NULL,reason TEXT NOT NULL,data TEXT NOT NULL,state TEXT NOT NULL,remote_id TEXT,error TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v3_capture_searches(id TEXT PRIMARY KEY,company INTEGER NOT NULL,name TEXT NOT NULL,data TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 0,updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v3_capture_candidates(id TEXT PRIMARY KEY,company INTEGER NOT NULL,source TEXT NOT NULL,external_id TEXT NOT NULL,data TEXT NOT NULL,state TEXT NOT NULL,priority TEXT NOT NULL,first_seen TEXT NOT NULL,last_seen TEXT NOT NULL,UNIQUE(company,source,external_id));
CREATE TABLE IF NOT EXISTS v3_capture_observations(id TEXT PRIMARY KEY,company INTEGER NOT NULL,candidate TEXT NOT NULL,kind TEXT NOT NULL,data TEXT NOT NULL,observed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v3_capture_runs(id TEXT PRIMARY KEY,company INTEGER NOT NULL,search TEXT NOT NULL,state TEXT NOT NULL,stats TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v3_capture_reports(id TEXT PRIMARY KEY,company INTEGER NOT NULL,day TEXT NOT NULL,data TEXT NOT NULL,document_id INTEGER,document_state TEXT NOT NULL,asana_state TEXT NOT NULL,error TEXT NOT NULL,UNIQUE(company,day));
CREATE TABLE IF NOT EXISTS v3_investments(id TEXT PRIMARY KEY,company INTEGER NOT NULL,candidate TEXT,input TEXT NOT NULL,result TEXT NOT NULL,actor TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v3_geo(id TEXT PRIMARY KEY,company INTEGER NOT NULL,input TEXT NOT NULL,result TEXT NOT NULL,state TEXT NOT NULL,actor TEXT NOT NULL,created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS v3_cases_scope ON v3_cases(company,state,created);
CREATE INDEX IF NOT EXISTS v3_capture_scope ON v3_capture_candidates(company,last_seen,id);
CREATE INDEX IF NOT EXISTS v3_capture_observations_scope ON v3_capture_observations(company,candidate,observed);

-- Version marker and expected companies, without expanding user authorizations.
INSERT INTO v3_companies(id,name,state) VALUES(24,'FERRYS INVERSIONES SL.','unverified') ON CONFLICT(id) DO NOTHING;
INSERT INTO v3_companies(id,name,state) VALUES(26,'INVERSIONES EL ITALIANO SL.','unverified') ON CONFLICT(id) DO NOTHING;
INSERT INTO v3_companies(id,name,state) VALUES(27,'INVERSIONES MAMA CARMEN SL.','unverified') ON CONFLICT(id) DO NOTHING;
INSERT INTO v3_companies(id,name,state) VALUES(28,'PATRIMONICE SL.','unverified') ON CONFLICT(id) DO NOTHING;
INSERT INTO v3_companies(id,name,state) VALUES(29,'ARMANDO MICALETTO SALAS.','unverified') ON CONFLICT(id) DO NOTHING;
INSERT INTO v3_companies(id,name,state) VALUES(30,'MARIA DEL CARMEN SALAS FERREIRO.','unverified') ON CONFLICT(id) DO NOTHING;
INSERT INTO v3_companies(id,name,state) VALUES(31,'JUAN NITO.','unverified') ON CONFLICT(id) DO NOTHING;
INSERT INTO v3_companies(id,name,state) VALUES(50,'MARIA DEL CARMEN MICALETTO SALAS.','unverified') ON CONFLICT(id) DO NOTHING;
INSERT INTO schema_versions(version,installed) VALUES('3.0-v3',CURRENT_TIMESTAMP::text) ON CONFLICT(version) DO NOTHING;
