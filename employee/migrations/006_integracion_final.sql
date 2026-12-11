-- Integration marker only; no employee, password or attendance is changed.
INSERT INTO hr_version(version) VALUES('6-integracion-final') ON CONFLICT DO NOTHING;
