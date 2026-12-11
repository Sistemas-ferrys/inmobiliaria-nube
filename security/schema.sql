CREATE TABLE IF NOT EXISTS security_mfa_factors(user_id TEXT NOT NULL,audience TEXT NOT NULL,secret_enc TEXT NOT NULL,enabled INTEGER NOT NULL,last_counter BIGINT NOT NULL,version TEXT NOT NULL,PRIMARY KEY(user_id,audience));
CREATE TABLE IF NOT EXISTS security_mfa_challenges(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,audience TEXT NOT NULL,binding TEXT NOT NULL,factor_version TEXT NOT NULL,expires BIGINT NOT NULL,used INTEGER NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS security_mfa_recovery(user_id TEXT NOT NULL,audience TEXT NOT NULL,digest TEXT NOT NULL,used INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(user_id,audience,digest));
CREATE TABLE IF NOT EXISTS security_mfa_limits(user_id TEXT NOT NULL,audience TEXT NOT NULL,count INTEGER NOT NULL,until_at BIGINT NOT NULL,PRIMARY KEY(user_id,audience));
CREATE TABLE IF NOT EXISTS security_mfa_sessions(token TEXT PRIMARY KEY,user_id TEXT NOT NULL,audience TEXT NOT NULL,version TEXT NOT NULL);
