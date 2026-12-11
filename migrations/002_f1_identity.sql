-- Preflight obligatorio antes de ejecutar sobre una base antigua.
-- Si esta consulta devuelve filas, revisar y desactivar manualmente el mapeo
-- erróneo tras copia de seguridad. NO eliminar contactos ni eventos.
SELECT external_id,COUNT(*) AS active_mappings
FROM senders WHERE channel='whatsapp' AND enabled=1
GROUP BY external_id HAVING COUNT(*)>1;
-- La creación falla de forma segura si hay duplicados sin resolver.
CREATE UNIQUE INDEX IF NOT EXISTS whatsapp_external_active
ON senders(external_id) WHERE channel='whatsapp' AND enabled=1;
