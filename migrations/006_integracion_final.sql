-- Integration marker only; no business rows or relationships are changed.
INSERT INTO schema_versions(version,installed) VALUES('3.0-fase6',CURRENT_TIMESTAMP::text) ON CONFLICT DO NOTHING;
