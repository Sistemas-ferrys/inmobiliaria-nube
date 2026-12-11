-- Additive, idempotent. No identities, credentials or histories are replaced.
CREATE TABLE IF NOT EXISTS hr_session_audiences(token TEXT PRIMARY KEY,user_id TEXT NOT NULL,audience TEXT NOT NULL,created TEXT NOT NULL);
INSERT INTO hr_version(version) VALUES('8-personal-cloud') ON CONFLICT DO NOTHING;
