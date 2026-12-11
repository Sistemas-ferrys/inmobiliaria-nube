-- Additive only. Prefer python -m cloud.db_bootstrap to apply tables AND grants.
CREATE TABLE IF NOT EXISTS ai_attempts(id TEXT PRIMARY KEY,request_id TEXT NOT NULL,company INTEGER NOT NULL,provider TEXT NOT NULL,model TEXT NOT NULL,created TEXT NOT NULL,state TEXT NOT NULL,usage TEXT NOT NULL,error TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_costs(id TEXT PRIMARY KEY,company INTEGER NOT NULL,created TEXT NOT NULL,estimated_microusd INTEGER NOT NULL,actual_microusd INTEGER,source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS contact_links(company INTEGER NOT NULL,channel TEXT NOT NULL,destination TEXT NOT NULL,contact_id INTEGER NOT NULL,evidence TEXT NOT NULL,verified TEXT NOT NULL,PRIMARY KEY(company,channel,destination));
CREATE TABLE IF NOT EXISTS conversation_summaries(company INTEGER NOT NULL,contact_id INTEGER NOT NULL,content TEXT NOT NULL,updated TEXT NOT NULL,PRIMARY KEY(company,contact_id));
CREATE TABLE IF NOT EXISTS memory_pending(id TEXT PRIMARY KEY,company INTEGER NOT NULL,contact_id INTEGER NOT NULL,event TEXT NOT NULL,content TEXT NOT NULL,state TEXT NOT NULL,error TEXT NOT NULL,created TEXT NOT NULL);
