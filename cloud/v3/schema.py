EXPECTED_COMPANIES={24:'FERRYS INVERSIONES SL.',26:'INVERSIONES EL ITALIANO SL.',27:'INVERSIONES MAMA CARMEN SL.',28:'PATRIMONICE SL.',29:'ARMANDO MICALETTO SALAS.',30:'MARIA DEL CARMEN SALAS FERREIRO.',31:'JUAN NITO.',50:'MARIA DEL CARMEN MICALETTO SALAS.'}
SCHEMA='''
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
'''
TABLES=frozenset('v3_companies v3_modules v3_accounts v3_secrets_requests v3_public_keys v3_cases v3_capture_searches v3_capture_candidates v3_capture_observations v3_capture_runs v3_capture_reports v3_investments v3_geo'.split())
MODULES=frozenset(('telegram_receive','telegram_reply','telegram_crm','asana_cases','capture','capture_export','capture_asana','cadastre'))
def enabled(store,company,module):
 if module not in MODULES:raise ValueError('Módulo no válido')
 with store.db() as c:r=c.execute('SELECT enabled FROM v3_modules WHERE company=? AND module=?',(company,module)).fetchone()
 return bool(r and r[0])
def install(store):
 from ..core import now
 with store.db() as c:
  c.executescript(SCHEMA)
  for company,name in EXPECTED_COMPANIES.items():c.execute("INSERT OR IGNORE INTO v3_companies(id,name,state) VALUES(?,?,'unverified')",(company,name))
  c.execute('INSERT OR IGNORE INTO schema_versions VALUES(?,?)',('3.0-v3',now().isoformat()))
