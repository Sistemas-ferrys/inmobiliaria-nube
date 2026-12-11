"""Additive, idempotent application migrations; no external CRM writes."""
from .customer_memory import SCHEMA as MEMORY_SCHEMA
from .v3.schema import SCHEMA as V3_SCHEMA
SCHEMA=V3_SCHEMA+MEMORY_SCHEMA+'''
CREATE TABLE IF NOT EXISTS interface_jobs(id TEXT PRIMARY KEY,company INTEGER NOT NULL,actor TEXT NOT NULL,kind TEXT NOT NULL,payload TEXT NOT NULL,state TEXT NOT NULL,result TEXT NOT NULL,error TEXT NOT NULL,created TEXT NOT NULL,expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS schema_versions(version TEXT PRIMARY KEY,installed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auth_users(id TEXT PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,role TEXT NOT NULL,companies TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS ai_requests(id TEXT PRIMARY KEY,company INTEGER NOT NULL,purpose TEXT NOT NULL,provider TEXT NOT NULL,model TEXT NOT NULL,created TEXT NOT NULL,state TEXT NOT NULL,reserved INTEGER NOT NULL,input_tokens INTEGER NOT NULL DEFAULT 0,output_tokens INTEGER NOT NULL DEFAULT 0,error TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS ai_responses(key TEXT PRIMARY KEY,answer TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY,company INTEGER NOT NULL,odoo_id INTEGER,reference TEXT NOT NULL,data TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 1,write_date TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'draft',UNIQUE(company,odoo_id));
CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY,company INTEGER NOT NULL,asset TEXT,filename TEXT NOT NULL,sha256 TEXT NOT NULL,text TEXT NOT NULL,extracted TEXT NOT NULL,state TEXT NOT NULL,created TEXT NOT NULL,UNIQUE(company,sha256));
CREATE TABLE IF NOT EXISTS document_sources(company INTEGER NOT NULL,source TEXT NOT NULL,document TEXT NOT NULL,etag TEXT NOT NULL,PRIMARY KEY(company,source));
CREATE TABLE IF NOT EXISTS delivery_times(job TEXT PRIMARY KEY,sent_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS channel_permissions(company INTEGER NOT NULL,channel TEXT NOT NULL,destination TEXT NOT NULL,purpose TEXT NOT NULL,state TEXT NOT NULL,accepted_at TEXT NOT NULL,authorization_text TEXT NOT NULL,evidence TEXT NOT NULL,actor TEXT NOT NULL,PRIMARY KEY(company,channel,destination,purpose));
CREATE TABLE IF NOT EXISTS commercial_consents(company INTEGER NOT NULL,destination TEXT NOT NULL,channel TEXT NOT NULL,state TEXT NOT NULL,question TEXT NOT NULL,response TEXT NOT NULL,accepted_at TEXT,event_id TEXT,contact_id INTEGER,preferences TEXT NOT NULL,sync_state TEXT NOT NULL,asked_at TEXT,offer_job TEXT,PRIMARY KEY(company,destination));
CREATE TABLE IF NOT EXISTS permission_events(id TEXT PRIMARY KEY,company INTEGER NOT NULL,destination TEXT NOT NULL,state TEXT NOT NULL,created TEXT NOT NULL,response TEXT NOT NULL,evidence TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS monthly_permissions(company INTEGER NOT NULL,contact_id INTEGER NOT NULL,period TEXT NOT NULL,job TEXT NOT NULL,PRIMARY KEY(company,contact_id,period));
CREATE TABLE IF NOT EXISTS portal_inquiries(id TEXT PRIMARY KEY,company INTEGER NOT NULL,data TEXT NOT NULL,state TEXT NOT NULL,contact_id INTEGER,lead_id INTEGER,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mail_ingress(id TEXT PRIMARY KEY,company INTEGER NOT NULL,account TEXT NOT NULL,validity TEXT NOT NULL,uid TEXT NOT NULL,raw_enc TEXT NOT NULL,received TEXT NOT NULL,state TEXT NOT NULL,error TEXT NOT NULL,sha256 TEXT NOT NULL,created TEXT NOT NULL,UNIQUE(account,validity,uid));
CREATE INDEX IF NOT EXISTS mail_ingress_queue ON mail_ingress(state,created);
CREATE TABLE IF NOT EXISTS document_sharing(document TEXT PRIMARY KEY,company INTEGER NOT NULL,enabled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS document_tokens(token TEXT PRIMARY KEY,document TEXT NOT NULL,company INTEGER NOT NULL,expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS channels(id TEXT PRIMARY KEY,company INTEGER NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,mode TEXT NOT NULL,config TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'pending_configuration',last_checked TEXT);
CREATE TABLE IF NOT EXISTS publications(id TEXT PRIMARY KEY,company INTEGER NOT NULL,asset TEXT NOT NULL,channel TEXT NOT NULL,kind TEXT NOT NULL,text TEXT NOT NULL,document TEXT,config TEXT NOT NULL,state TEXT NOT NULL,due TEXT NOT NULL,approved_hash TEXT,approved_by TEXT,approved_at TEXT,remote_id TEXT,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS publication_days(company INTEGER NOT NULL,channel TEXT NOT NULL,day TEXT NOT NULL,publication TEXT NOT NULL,PRIMARY KEY(company,channel,day));
CREATE TABLE IF NOT EXISTS community_messages(id TEXT PRIMARY KEY,company INTEGER NOT NULL,channel TEXT NOT NULL,remote_id TEXT NOT NULL,author TEXT NOT NULL,text TEXT NOT NULL,created TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'new',lead_id TEXT,UNIQUE(channel,remote_id));
CREATE TABLE IF NOT EXISTS scheduled_runs(key TEXT PRIMARY KEY,created TEXT NOT NULL,state TEXT NOT NULL,detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS integration_checks(key TEXT PRIMARY KEY,state TEXT NOT NULL,checked TEXT NOT NULL,detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS email_replies(id TEXT PRIMARY KEY,company INTEGER NOT NULL,campaign TEXT NOT NULL,sender TEXT NOT NULL,destination TEXT NOT NULL,body TEXT NOT NULL,received TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'pending',remote_id TEXT);
CREATE TABLE IF NOT EXISTS campaign_tracking(job TEXT PRIMARY KEY,company INTEGER NOT NULL,status TEXT NOT NULL,updated TEXT NOT NULL,detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provider_observations(id TEXT PRIMARY KEY,company INTEGER NOT NULL,job TEXT NOT NULL,kind TEXT NOT NULL,created TEXT NOT NULL,verified INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS approval_history(id TEXT PRIMARY KEY,company INTEGER NOT NULL,kind TEXT NOT NULL,object_id TEXT NOT NULL,actor TEXT NOT NULL,created TEXT NOT NULL,payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approval_snapshots(campaign TEXT PRIMARY KEY,digest TEXT NOT NULL,actor TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS exclusions(company INTEGER NOT NULL,channel TEXT NOT NULL,destination TEXT NOT NULL,reason TEXT NOT NULL,created TEXT NOT NULL,PRIMARY KEY(company,channel,destination));
CREATE TABLE IF NOT EXISTS crm_pending(id TEXT PRIMARY KEY,company INTEGER NOT NULL,payload TEXT NOT NULL,state TEXT NOT NULL,created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_thread_time ON events(thread,created,id);
CREATE INDEX IF NOT EXISTS assets_company_order ON assets(company,write_date,id);
CREATE INDEX IF NOT EXISTS events_queue ON events(state,kind,created);
CREATE INDEX IF NOT EXISTS outbox_source_time ON outbound(source,kind,created,id);
CREATE INDEX IF NOT EXISTS outbox_queue ON outbound(state,created);
CREATE INDEX IF NOT EXISTS posts_due ON publications(state,due);
CREATE INDEX IF NOT EXISTS usage_period ON ai_requests(company,created);
'''

def install(store):
    import os
    if os.getenv('APP_SCHEMA_MANAGED')=='true':return
    from .core import now
    with store.db() as c:
        c.executescript(SCHEMA)
        from security.mfa import migrate
        migrate(c)
        c.execute('INSERT OR IGNORE INTO schema_versions VALUES(?,?)',('0.5-f1',now().isoformat()))
        c.execute('INSERT OR IGNORE INTO schema_versions VALUES(?,?)',('0.7-chatbot-api-memory',now().isoformat()))
        from .v3.schema import EXPECTED_COMPANIES
        for company,name in EXPECTED_COMPANIES.items():c.execute("INSERT OR IGNORE INTO v3_companies(id,name,state) VALUES(?,?,'unverified')",(company,name))
        c.execute('INSERT OR IGNORE INTO schema_versions VALUES(?,?)',('3.0-v3',now().isoformat()))

